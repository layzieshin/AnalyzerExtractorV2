"""Preview and explicitly consolidate the four verified legacy rule pairs only."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from uuid import uuid4

from src.assaycandidate.api import assay_bindings, canonical_assay_key
from src.ruleresolver.api import validate_rules_integrity

from .errors import RuleSuiteError
from .identity_cases import _catalogue_path, _load_catalogue
from .json_io import _read_json_object, _write_bytes_atomic, _write_json_atomic
from .lifecycle import rulesuite_lifecycle_lock

_PAIRS = (("(42d4)", "(e9f6)", "Anti-Centromeres IgG"),
          ("(1c9e)", "(78ed)", "ANA Screen IgG"),
          ("(0437)", "(1c39)", "Anti-DFS70 IgG"),
          ("(0753)", "(2d71)", "Anti-ENA ProfilePlus 1 IgG"))


def _fingerprint(files):
    return hashlib.sha256(json.dumps({name: hashlib.sha256(raw).hexdigest()
                                      for name, raw in files.items()}, sort_keys=True).encode()).hexdigest()


def _inspect(root):
    folder = root / "rules"
    if folder.resolve() != folder:
        raise RuleSuiteError("Umgeleiteter Regelordner.")
    files = {}
    for path in folder.glob("*.json"):
        if path.resolve() != path or not path.is_file():
            raise RuleSuiteError("Unzulässige Regeldatei.")
        files[path.name] = path.read_bytes()
    index = json.loads(files["index.json"])
    bindings = assay_bindings(index)
    cases = _load_catalogue(_catalogue_path(root))["cases"].values()
    busy = set()
    for case in cases:
        if case["status"] != "activated":
            for row in [case, *case.get("candidate_assays", [])]:
                busy.add(canonical_assay_key(row["assay_key"]))
    for draft in (folder / "drafts").glob("*.draft.json"):
        busy.add(canonical_assay_key(_read_json_object(draft)["assay_key"]))
    pairs = []
    for first, second, name in _PAIRS:
        if first not in bindings or second not in bindings:
            continue
        a, b = bindings[first][1], bindings[second][1]
        if a is b:
            continue
        reason = ""
        if {first, second} & busy:
            reason = "Offener Entwurf oder Kennungsfall"
        elif any(row.get("additional_assay_keys") for row in (a, b)):
            reason = "Bereits weitere Kennungen zugeordnet"
        elif any(set(row) - {"assay_key", "ruleset_file", "additional_assay_keys"} for row in (a, b)):
            reason = "Eigene Katalogangaben"
        else:
            left, right = (json.loads(files[row["ruleset_file"]]) for row in (a, b))
            if (left.pop("assay_key") != first or right.pop("assay_key") != second
                    or left.get("assay_name") != name or left != right):
                reason = "Individuelle Regel oder abweichende Kennung"
        pairs.append(dict(name=name, primary=first, secondary=second, reason=reason))
    token = hashlib.sha256((_fingerprint(files) + json.dumps(pairs)).encode()).hexdigest()
    return dict(pairs=pairs, token=token), files, index


def preview_consolidation(project_root: str):
    return _inspect(Path(project_root).resolve())[0]


def consolidate_rules(project_root: str, expected_token: str):
    root = Path(project_root).resolve()
    folder = root / "rules"
    path = folder / "index.json"
    with rulesuite_lifecycle_lock(str(root)):
        preview, files, index = _inspect(root)
        chosen = [p for p in preview["pairs"] if not p["reason"]]
        if not chosen:
            return {"count": 0}
        if preview["token"] != expected_token:
            raise RuleSuiteError("Regelbestand geändert. Bitte Vorschau neu laden.")
        report = validate_rules_integrity(str(folder), str(path))
        if any(report.values()):
            raise RuleSuiteError("Bitte zuerst die Integrität der Regeln prüfen.")
        backup = _catalogue_path(root).parent / ("backup-" + uuid4().hex)
        backup.mkdir(parents=True)
        for name, payload in files.items():
            _write_bytes_atomic(backup / name, payload)
        if any((backup / name).read_bytes() != payload for name, payload in files.items()):
            raise RuleSuiteError("Sicherung nicht vollständig.")
        archive = backup / "archived"
        archive.mkdir()
        bindings = assay_bindings(index)
        retired = []
        for pair in chosen:
            a = bindings[pair["primary"]][1]
            b = bindings[pair["secondary"]][1]
            a["additional_assay_keys"] = [pair["secondary"]]
            index["assays"].remove(b)
            retired.append(b["ruleset_file"])
        updated = json.dumps(index, indent=2, ensure_ascii=False).encode()
        _write_json_atomic(backup / "transition.json", {
            "files_sha256": _fingerprint(files), "archive": retired,
            "new_index_sha256": hashlib.sha256(updated).hexdigest()})
        if _inspect(root)[0] != preview:
            raise RuleSuiteError("Bestand seit der Vorschau geändert.")
        # Publish one index switch. The complete original catalog remains in
        # backup even if the machine stops in the subsequent file moves.
        try:
            _write_bytes_atomic(path, updated)
            for name in retired:
                source = folder / name
                if source.read_bytes() != files[name] or path.read_bytes() != updated:
                    raise RuleSuiteError("Regelbestand während der Übernahme geändert.")
                source.rename(archive / name)
            if any(validate_rules_integrity(str(folder), str(path)).values()):
                raise RuleSuiteError("Abschlussprüfung fehlgeschlagen.")
        except Exception as exc:
            for name in retired:
                if (archive / name).is_file() and not (folder / name).exists():
                    (archive / name).rename(folder / name)
            if path.read_bytes() == updated and all((folder / f).is_file() for f in retired):
                _write_bytes_atomic(path, files["index.json"])
            raise RuleSuiteError(f"Übernahme abgebrochen. Sicherung: {backup}") from exc
        return {"count": len(chosen), "backup": str(backup)}
