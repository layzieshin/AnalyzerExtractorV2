"""Dry trial on one already proven section. No draft or approval during preview."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from src.assaycandidate.api import canonical_assay_key
from src.extractor.api import inspect_fields, extract_record, ExtractionError
from src.ruleresolver.api import RuleSet

from .errors import RuleSuiteError
from .header_aliases import excluded_candidate_keys_for_ruleset_source
from .identity_cases import _active_catalogue, _historical_names, _name_key, _digest
from .identity_authoring import _cases_for_key
from .lifecycle import _active_ruleset_path, rulesuite_lifecycle_lock
from .clone import clone_ruleset_to_draft


def trial_template(project_root, source_key, section, *, store, proof, confirmation=None):
    root = Path(project_root)
    key, name, block = section
    with rulesuite_lifecycle_lock(str(root)):
        active, version = _active_catalogue(root)
        index = json.loads((root / "rules/index.json").read_bytes())
        inactive = index.get("inactive_groups", {})
        if (key in active or key in inactive or any(key in keys for keys in inactive.values())
                or _cases_for_key(root, key)):
            raise RuleSuiteError("Kennung bereits vergeben oder unter Änderungen in Bearbeitung.")
        names = [entry["assay_name"] for entry in active.values()]
        names.extend(entry["name"] for entry in _historical_names(root, store, active))
        if not name or any(_name_key(n) == _name_key(name) for n in names):
            raise RuleSuiteError("Bekannter Test. Bitte Kennung unter Änderungen prüfen.")
        _, filename, raw = _active_ruleset_path(str(root), source_key)
        sha = hashlib.sha256(raw).hexdigest()
        if sha != active[canonical_assay_key(source_key)]["rule_sha256"]:
            raise RuleSuiteError("Vorlage geändert. Bitte neu prüfen.")
        data = json.loads(raw)
        data.update(assay_name=name, assay_key=key)
        token = _digest([proof, key, name, _digest(block), source_key, sha, version])
        if confirmation is not None:
            if token != confirmation:
                raise RuleSuiteError("Vorlage oder Bericht geändert. Bitte neu prüfen.")
            return clone_ruleset_to_draft(str(root), source_key, key, name,
                                          expected_source=data)
    template = RuleSet(key, filename, data)
    try:
        inspection = inspect_fields(block, data["extract_rules"])
        try:
            extract_record(block, template)
            usable = True
        except ExtractionError:
            usable = False
    except (re.error, ValueError, KeyError, TypeError, RuntimeError) as exc:
        raise RuleSuiteError("Ungültige Vorlage. Bitte in der RuleSuite prüfen.") from exc
    if not inspection:
        raise RuleSuiteError("Vorlage ohne Felder.")
    headers = excluded_candidate_keys_for_ruleset_source()
    for row in inspection:
        row["header"] = row["key"] in headers
    specific = [f for f in inspection if not f["header"]]
    if not specific:
        grade, reason = "yellow", "Nur Kopfdaten – keine Kontrollwerte definiert."
    elif not any(f["value"] for f in specific):
        grade, reason = "red", "Kein assayspezifischer Wert gefunden."
    elif usable and all(f["status"] == "ok" for f in inspection):
        grade, reason = "green", "Alle Felder eindeutig gefunden. Keine fachliche Freigabe."
    else:
        grade, reason = "yellow", "Fehlende oder mehrdeutige Treffer, Chargenregel und Identitätsfelder prüfen."
    return dict(token=token, name=name, fields=inspection, grade=grade, reason=reason)
