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


def _environment() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.startswith("ARE_")}


def _install(setup: Path, program: Path, data: Path | None, *, reject=False) -> None:
    args = [str(setup), "/VERYSILENT", "/NORESTART", "/NOICONS", "/SUPPRESSMSGBOXES",
            "/NOCLOSEAPPLICATIONS", "/TASKS=", f"/DIR={program}"]
    if data:
        args.append(f"/DATADIR={data}")
    process = subprocess.run(args, cwd=setup.parent, env=_environment(), timeout=150)
    if reject:
        _check(process.returncode != 0, "accepted an unrelated data directory")
    else:
        _check(process.returncode == 0, f"installation failed: {process.returncode}")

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
    _install(installer, program, other, reject=True)
    _check(before == _hashes(other) and not program.exists(), "unsafe directory was modified")
    _install(installer, program, data)
    _check(_hashes(data / "rules") == _hashes(source / "rules"), "wrong initial rules")
    _probe(program, data, source)
    print("[setup] first install from a marked download passed", flush=True)

    # Simulate editable rule files, a deliberately absent rule reference file and user data.
    rules = data / "rules"
    with (rules / "index.json").open("ab") as stream:
        stream.write(b" ")
    (rules / "README.md").rename(rules / "personal-notes.txt")
    for item in ("storage/preserve.sqlite", "input/test.pdf", "settings.json", "jobs/test.json"):
        path = data / item
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(b"test sentinel")
    old = _hashes(data)
    _install(installer, program, None)
    _check(_hashes(data) == old, "update modified user files")
    _probe(program, data, source)
    print("[setup] update preserved the selected data root and all user bytes", flush=True)
    if registered:
        uninstaller, = program.glob("unins*.exe")
        subprocess.run([str(uninstaller), "/VERYSILENT", "/NORESTART", "/SUPPRESSMSGBOXES"],
                       cwd=test, timeout=120, check=True, env=_environment())
        _check(not (program / (PRODUCT + ".exe")).exists(), "uninstall incomplete")
        _check(_hashes(data) == old, "uninstall modified user files")
        print("[setup] uninstall preserved user files", flush=True)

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
        shutil.copyfile(delivery, output)
    print(f"[setup] verified installer: {output}", flush=True)
