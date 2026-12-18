"""Private Inno Setup build and install checks for the canonical onedir builder."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

PRODUCT = "AnalyzerResultExtractorV2"


def _hashes(folder: Path) -> dict[str, str]:
    result = {}
    for path in folder.rglob("*"):
        if path.is_file():
            with path.open("rb") as stream:
                result[path.relative_to(folder).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    return result


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(f"[setup] {message}")


def _check_backup(data: Path, before: dict[str, str], added: dict[str, str] | None = None,
                  *, previous: str = "") -> dict[str, str]:
    """Only the verified new snapshot and explicitly approved repairs may appear."""
    after = _hashes(data)
    prefix = "storage/Regelsicherungen/"
    fresh = {p[len(prefix):].split("/")[0] for p in after.keys() - before.keys() if p.startswith(prefix)}
    _check(len(fresh) == 1, "expected exactly one new backup")
    name = fresh.pop()
    folder = data / prefix / name
    _check(not name.endswith(".partial") and (folder / "manifest.json").is_file(), "incomplete backup")
    report = json.loads((folder / "manifest.json").read_text(encoding="utf-8-sig"))
    if previous:
        _check(report["from"] == previous and f"_v{previous}" in name, "wrong predecessor")
    expected = {p[6:]: h for p, h in before.items() if p.startswith("rules/")}
    _check(expected and _hashes(folder / "rules") == expected, "backup does not restore original rules")
    inventory = {p.relative_to(folder / "rules").as_posix() + "/": None
                 for p in (folder / "rules").rglob("*") if p.is_dir()}
    _check(report["sha256"] == {**expected, **inventory}, "backup manifest mismatch")
    _check({p: h for p, h in after.items() if not p.startswith(prefix + name + "/")}
           == {**before, **(added or {})}, "unexpected change outside new backup")
    return after


def _environment() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.startswith("ARE_")}


def _install(setup: Path, program: Path, data: Path | None, *, reject: str = "", confirm=False) -> None:
    args = [str(setup), "/VERYSILENT", "/NORESTART", "/NOICONS", "/SUPPRESSMSGBOXES",
            "/NOCLOSEAPPLICATIONS", "/TASKS=", f"/DIR={program}"]
    if data:
        args.append(f"/DATADIR={data}")
    if confirm:
        args.append("/CONFIRMRULES=1")
    with tempfile.TemporaryDirectory(prefix="ARE setup check ") as folder:
        log = Path(folder) / "setup.log"
        process = subprocess.run([*args, f"/LOG={log}"], cwd=setup.parent, env=_environment(), timeout=150)
        reason = ""
        if process.returncode and log.is_file():
            for line in log.read_text(encoding="utf-8-sig", errors="replace").splitlines():
                if "PrepareToInstall failed: " in line:
                    reason = line.split("PrepareToInstall failed: ", 1)[1].strip()
    if reject:
        _check(process.returncode == 7 and reason.startswith(reject),
               f"expected refusal '{reject}', got {process.returncode}: {reason}")
    else:
        _check(process.returncode == 0, f"{setup.name} failed: {process.returncode}: {reason}")

def _probe(program: Path, data: Path, source: Path) -> None:
    marker = (program / "are-data.path").read_text(encoding="utf-8-sig").strip()
    _check(Path(marker) == data, "wrong data root")
    _check(not (program / "rules").exists(), "installer mixed program and data")
    for name in (PRODUCT + ".exe", "build-info.json"):
        _check((program / name).read_bytes() == (source / name).read_bytes(), name)
    _check(_hashes(program / "_internal") == _hashes(source / "_internal"), "installed binary mismatch")
    host = program / "_internal/AREWebView"
    reply = subprocess.run([str(host / "AREWebView.exe"), "--probe"], cwd=host,
                           stdin=subprocess.DEVNULL, env=_environment(), capture_output=True, timeout=70)
    _check(reply.returncode == 0 and reply.stdout.strip() == b"ARE_WEBVIEW_READY", "WebView not ready")
    subprocess.run([str(program / (PRODUCT + ".exe"))], cwd=program,
                   env=dict(_environment(), ARE_SMOKE_EXIT="1"), check=True, timeout=60)

def _check_data_roots(installer: Path, program: Path, source: Path, test: Path, other: Path) -> None:
    expected = _hashes(source / "rules")
    marker = program / "are-data.path"
    original = marker.read_bytes()
    empty = test / "Leere Regeln"
    (empty / "rules").mkdir(parents=True)
    _install(installer, program, empty)
    _check(_hashes(empty / "rules") == expected, "empty rules directory was not populated")
    _check(Path(marker.read_text(encoding="utf-8-sig").strip()) == empty, "data root not switched")
    print("[setup] existing install switched to empty rules directory", flush=True)

    _install(installer, program, other, confirm=True)
    _check((other / "keep.txt").read_bytes() == b"untouched" and _hashes(other / "rules") == expected,
           "confirmed initialization changed existing data or missed a rule")
    print("[setup] confirmed non-empty folder initialized without replacement", flush=True)

    first, second = [row["ruleset_file"] for row in json.loads(
        (source / "rules/index.json").read_bytes())["assays"][:2]]
    rules = other / "rules"
    (rules / first).rename(rules / "saved.txt")
    with (rules / second).open("ab") as stream:
        stream.write(b"\n ")
    before = _hashes(other)
    _install(installer, program, None, reject="Regeln nicht geändert.")
    _check(_hashes(other) == before, "unconfirmed repair modified files")
    _install(installer, program, None, confirm=True)
    _check_backup(other, before, {f"rules/{first}": expected[first]})
    print("[setup] repair of a missing standard rule only after confirmation", flush=True)

    # Keep an intentionally reduced catalog. Nothing may be added, even if repair is enabled.
    custom = test / "Individual" / "rules"
    custom.mkdir(parents=True)
    index = json.loads((source / "rules/index.json").read_bytes())
    index["assays"] = index["assays"][1:2]
    (custom / "index.json").write_text(json.dumps(index), encoding="utf-8")
    shutil.copyfile(rules / second, custom / second)
    before = _hashes(custom.parent)
    _install(installer, program, custom.parent, confirm=True)
    _check_backup(custom.parent, before)
    print("[setup] intentionally reduced catalog preserved", flush=True)

    (rules / "index.json").rename(rules / "saved-index.txt")
    before = _hashes(other)
    previous = marker.read_bytes()
    _install(installer, program, other, reject="Regeln nicht geändert.")
    _check(_hashes(other) == before and marker.read_bytes() == previous, "declined repair redirected data")
    _install(installer, program, other, confirm=True)
    _check_backup(other, before, {"rules/index.json": expected["index.json"]})
    print("[setup] missing index recovered without replacing edited rules", flush=True)

    _install(installer, program, test / "New")
    _check(_hashes(test / "New/rules") == expected, "previous install blocked a new data folder")
    _install(installer, program, Path(original.decode("utf-8-sig").strip()))
    _check(marker.read_bytes() == original, "could not reselect existing data")
    print("[setup] new data root and previous data root both selectable", flush=True)


def _qualify(setup: Path, source: Path, test: Path, *, registered: bool) -> None:
    installer = test / setup.name
    shutil.copyfile(setup, installer)
    # Reproduce the Internet-zone origin on the QA copy only. Do not remove any marks.
    with open(str(installer) + ":Zone.Identifier", "wb") as stream:
        stream.write(b"[ZoneTransfer]\r\nZoneId=3\r\n")
    program, data = test / "App", test / "Daten ü"
    other = test / "unrelated"
    other.mkdir()
    (other / "keep.txt").write_bytes(b"untouched")
    before = _hashes(other)
    _install(installer, program, other, reject="Regeln nicht geändert.")
    _check(before == _hashes(other) and not program.exists(), "unsafe directory was modified")
    _install(installer, program, data)
    _check(_hashes(data / "rules") == _hashes(source / "rules"), "wrong initial rules")
    _probe(program, data, source)
    print("[setup] first install from a marked download passed", flush=True)
    _check_data_roots(installer, program, source, test, other)

    # Simulate editable rule files, a deliberately absent rule reference file and user data.
    rules = data / "rules"
    with (rules / "index.json").open("ab") as stream:
        stream.write(b" ")
    (rules / "README.md").rename(rules / "personal-notes.txt")
    for item in ("storage/preserve.sqlite", "input/test.pdf", "settings.json", "jobs/test.json"):
        path = data / item
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(b"test sentinel")
    for subdir in ("drafts", "history", "inactive", "trash"):
        (rules / subdir).mkdir(exist_ok=True)
        (rules / subdir / "Prüfung.json").write_bytes(b"synthetic rule")
    (rules / "drafts/.editing.lock").write_bytes(b"in use")
    old = _hashes(data)
    binaries = _hashes(program)
    _install(installer, program, None, reject="Regelsicherung fehlgeschlagen.")
    _check(_hashes(data) == old and _hashes(program) == binaries, "locked update wrote files")
    (rules / "drafts/.editing.lock").rename(test / "released-lock")
    unavailable = test / "temporarily-offline"
    rules.rename(unavailable)
    old = _hashes(data)
    _install(installer, program, None, reject="Regelsicherung fehlgeschlagen.")
    _check(_hashes(data) == old and not rules.exists() and _hashes(program) == binaries,
           "missing rule root was silently recreated")
    unavailable.rename(rules)
    blocked = test / "blocked"
    shutil.copytree(rules, blocked / "rules")
    (blocked / "storage").write_bytes(b"blocked backup path")
    old = _hashes(blocked)
    _install(installer, program, blocked, reject="Regelsicherung fehlgeschlagen.")
    _check(_hashes(blocked) == old and _hashes(program) == binaries, "backup failure changed installation")
    print("[setup] busy, unavailable and unwritable rules refused before installation", flush=True)
    old = _hashes(data)
    _install(installer, program, None)
    old = _check_backup(data, old, previous=_installed_version(source))
    _probe(program, data, source)
    print("[setup] update preserved the selected data root and all user bytes", flush=True)
    if registered:
        uninstaller, = program.glob("unins*.exe")
        subprocess.run([str(uninstaller), "/VERYSILENT", "/NORESTART", "/SUPPRESSMSGBOXES"],
                       cwd=test, timeout=120, check=True, env=_environment())
        _check(not (program / (PRODUCT + ".exe")).exists(), "uninstall incomplete")
        _check(_hashes(data) == old, "uninstall modified user files")
        print("[setup] uninstall preserved user files", flush=True)

def _previous_setups() -> dict[str, Path]:
    """Use only pinned, published installers on the disposable Windows runner."""
    pins = {
        "2.5.3": "f2b94281a7a4d7402a7d3abdbe15414305dbd662a376a1252e9bc3be855dcf45",
        "2.6.0": "da08807be5cb3eb29435ef8658337c8a6660ce34e2962f65db4307519a500bdc",
        "2.6.1": "885647efc3137892942a779cc1e9349d8412131af90120fd7b6b1d9b5c666eb1",
        "2.7.1": "8a3567ab1a97ed0b145a8d0a390087c4085639c528133a35ebe8de221f84d6e0",
        "2.7.0": "55a386bb44fec79edbf1d13b4e7c44f48a0966e5bf2ab45a357d4d9b39bdc4e3",
        "2.6.3": "9aae2bc6a75297336ad0d9093003dfc516e74558e418542977a577537a7349b6",
        "2.6.2": "f089032d993a4855466a0b492f8e4fef53763fc2ebc5293882203522d14b565d",
    }
    directory = Path(os.environ["ARE_UPGRADE_SETUPS"])
    installers = {}
    for version, digest in pins.items():
        path = directory / f"{PRODUCT}-v{version}-Setup-x64.exe"
        with path.open("rb") as stream:
            _check(hashlib.file_digest(stream, "sha256").hexdigest() == digest, f"invalid setup {version}")
        installers[version] = path
    return installers


def _installed_version(program: Path) -> str:
    return json.loads((program / "build-info.json").read_bytes())["version"]


def _qualify_upgrades(setup: Path, source: Path, test: Path, previous: dict[str, Path], *, registered: bool):
    target = _installed_version(source)
    for chain in (("2.7.1",), ("2.7.0",), ("2.6.3",), ("2.6.2",), ("2.6.1",), ("2.5.3",), ("2.5.3", "2.6.0")):
        folder = test / ("upgrade-" + "-".join(chain))
        folder.mkdir()
        program, data = folder / "App", folder / "Existing Data"
        _install(previous[chain[0]], program, data)
        _check(_installed_version(program) == chain[0], "wrong starting version")
        assets = program / "_internal/AREWebView/client/assets"
        stale = [p for p in assets.iterdir() if not (source / p.relative_to(program)).exists()]
        expected = [".css", ".js"]
        _check(sorted(p.suffix for p in stale) == expected, "unexpected stale client assets")
        (data / "storage").mkdir(exist_ok=True)
        (data / "storage/user.sqlite").write_bytes(b"synthetic data sentinel")
        with (data / "rules/Anti-MPO IgG.json").open("ab") as stream:
            stream.write(b"  ")
        if chain in (("2.6.1",), ("2.6.2",), ("2.6.3",), ("2.7.0",), ("2.7.1",)):
            catalog = data / "rules/index.json"
            payload = json.loads(catalog.read_bytes())
            # A reduced catalogue must not leave an orphan in the active directory.
            removed = payload["assays"].pop()
            inactive = data / "rules/inactive"
            inactive.mkdir(exist_ok=True)
            (data / "rules" / removed["ruleset_file"]).rename(inactive / removed["ruleset_file"])
            catalog.write_text(json.dumps(payload), encoding="utf-8")
            drafts = data / "rules/drafts"
            drafts.mkdir(exist_ok=True)
            (drafts / "unpublished.draft.json").write_bytes(b"{}")
            from src.ruleresolver.api import validate_rules_integrity
            report = validate_rules_integrity(str(data / "rules"), str(catalog))
            _check(len(payload["assays"]) == 20 and not any(report.values()),
                   f"invalid custom upgrade fixture: {report}")
        original = _hashes(data)
        if len(chain) == 1:
            # Unknown or modified assets must refuse the update before any writes.
            victim = stale[0]
            before = victim.read_bytes()
            victim.write_bytes(b"modified test asset")
            _install(setup, program, None, reject="Unbekannte oder veränderte WebView-Datei.")
            _check(victim.read_bytes() == b"modified test asset" and _installed_version(program) == chain[0]
                   and _hashes(data) == original, "modified file not protected")
            victim.write_bytes(before)
            print("[setup] refused modified legacy asset before update", flush=True)
        for version in chain[1:]:
            _install(previous[version], program, None)
            _check(_installed_version(program) == version and all(p.exists() for p in stale),
                   "did not reproduce the broken intermediate client")
        _install(setup, program, None)
        _check(_installed_version(program) == target, "update version mismatch")
        _check(not any(p.exists() for p in stale) and not list(program.glob("are-upgrade-*")),
               "retired client assets remain")
        original = _check_backup(data, original, previous=chain[-1])
        _probe(program, data, source)
        if registered:
            uninstaller, = program.glob("unins*.exe")
            subprocess.run([str(uninstaller), "/VERYSILENT", "/NORESTART", "/SUPPRESSMSGBOXES"],
                           cwd=test, timeout=120, check=True, env=_environment())
            _check(not (program / (PRODUCT + ".exe")).exists(), "upgrade uninstall incomplete")
        _check(_hashes(data) == original, "upgrade verification or uninstall modified user data")
        print(f"[setup] {' -> '.join((*chain, target))}: WebView, assets and user files passed", flush=True)


def build_and_qualify(source: Path, version: str) -> None:
    compiler = Path(os.environ["ARE_ISCC"]).resolve(strict=True)
    bootstrapper = Path(os.environ["ARE_WEBVIEW_BOOTSTRAPPER"]).resolve(strict=True)
    script = Path(__file__).with_name(PRODUCT + ".iss")
    output = source.parent / f"{PRODUCT}-v{version}-Setup-x64.exe"
    _check(not output.exists(), f"refusing to overwrite {output}")
    _check(not (source / "_internal/AREWebView/Runtime").exists(), "unexpected fixed runtime")
    _check(json.loads((source / "build-info.json").read_bytes())["version"] == version, "version drift")
    args = [str(compiler), "/Q", f"/DProductVersion={version}", f"/DBundle={source}",
            f"/DBootstrapper={bootstrapper}"]
    with tempfile.TemporaryDirectory(prefix="ARE setup ") as temp:
        test = Path(temp)
        inventory = test / "standard-rules.txt"
        index = json.loads((source / "rules/index.json").read_bytes())
        names = [row["ruleset_file"] for row in index["assays"]]
        _check(bool(names) and all(Path(name).name == name and "\r" not in name and "\n" not in name
                                   for name in names), "invalid standard rule filenames")
        inventory.write_text("\n".join(names), encoding="utf-8-sig")
        args.append(f"/DRuleInventory={inventory}")
        production = test / "delivery"
        production.mkdir()
        subprocess.run([*args, f"/O{production}", str(script)], check=True, timeout=240)
        delivery = production / output.name
        hosted = os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("ARE_SETUP_HOSTED") == "github-hosted"
        candidate = delivery
        if not hosted:
            # Do not register an application or change shortcuts on the developer PC.
            sandbox = test / "sandbox"
            sandbox.mkdir()
            subprocess.run([*args, "/DSandboxCheck=1", f"/O{sandbox}", str(script)], check=True, timeout=240)
            candidate = sandbox / output.name
        _qualify(candidate, source, test, registered=hosted)
        if hosted:
            _qualify_upgrades(delivery, source, test, _previous_setups(), registered=True)
        shutil.copyfile(delivery, output)
    print(f"[setup] verified installer: {output}", flush=True)
