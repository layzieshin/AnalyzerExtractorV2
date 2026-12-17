from __future__ import annotations

import json
import hashlib
import re
from pathlib import Path
from typing import Any, Dict

from src.assaycandidate.api import assay_bindings, canonical_assay_key
from .model import RuleSet


class RuleResolverError(RuntimeError):
    pass


def verifies_rule_binding(snapshot: dict, key: str) -> bool:
    """Check only frozen evidence; a later catalog may be entirely different."""
    rule = snapshot.get("ruleset", {})
    binding = snapshot.get("rule_binding")
    if binding is None:
        return rule.get("assay_key") == key
    try:
        index = binding["index"]
        if (binding["version"] != 1 or binding["matched_key"] != key or
                hashlib.sha256(index.encode()).hexdigest() != binding["index_sha256"]):
            return False
        raw, row = assay_bindings(json.loads(index))[canonical_assay_key(key)]
        return (raw == key and row["assay_key"] == rule["assay_key"]
                and row["ruleset_file"] == snapshot["ruleset_file"])
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


class RuleResolver:
    def resolve_ruleset(self, assay_key: str, rules_dir: str, rules_index_path: str, *, index_bytes=None) -> RuleSet:
        try:
            raw = Path(rules_index_path).read_bytes() if index_bytes is None else index_bytes
            mapping = assay_bindings(json.loads(raw))
        except Exception as e:
            raise RuleResolverError(f"Cannot read index.json: {e}") from e
        matched = mapping.get(canonical_assay_key(assay_key))
        if not matched:
            raise RuleResolverError(f"Unknown assay_key: {assay_key}")
        assay_key, row = matched
        ruleset_file = row.get("ruleset_file")
        if not isinstance(ruleset_file, str) or not ruleset_file or Path(ruleset_file).name != ruleset_file:
            raise RuleResolverError("Invalid ruleset_file")
        path = Path(rules_dir) / ruleset_file
        if path.resolve().parent != Path(rules_dir).resolve():
            raise RuleResolverError("Invalid ruleset_file")
        if not path.exists():
            raise RuleResolverError(f"RuleSet file not found: {path}")

        try:
            source_bytes = path.read_bytes()
            source_text = source_bytes.decode("utf-8")
            data: Dict[str, Any] = json.loads(source_text)
        except Exception as e:
            raise RuleResolverError(f"Cannot parse RuleSet JSON: {e}") from e

        if data.get("assay_key") != row["assay_key"]:
            raise RuleResolverError("RuleSet assay_key mismatch")

        for req in ("lot_rule", "extract_rules", "excel_rules"):
            if req not in data:
                raise RuleResolverError(f"RuleSet missing required section: {req}")

        _validate_runtime_ruleset(data)
        binding = None
        if row.get("additional_assay_keys"):
            binding = {"version": 1, "index_sha256": hashlib.sha256(raw).hexdigest(),
                       "index": raw.decode("utf-8"), "matched_key": assay_key}
        return RuleSet(assay_key=assay_key, binding=binding, ruleset_file=ruleset_file, data=data,
                       source_text=source_text, source_sha256=hashlib.sha256(source_bytes).hexdigest())


def _validate_runtime_ruleset(data: Dict[str, Any]) -> None:
    lot_rule = data.get("lot_rule")
    if not isinstance(lot_rule, dict):
        raise RuleResolverError("RuleSet lot_rule must be object")
    lot_regex = str(lot_rule.get("regex", "")).strip()
    if not lot_regex:
        raise RuleResolverError("RuleSet lot_rule.regex missing")
    try:
        re.compile(lot_regex)
    except re.error as e:
        raise RuleResolverError(f"RuleSet lot_rule.regex invalid: {e}") from e

    extract_rules = data.get("extract_rules")
    if not isinstance(extract_rules, dict):
        raise RuleResolverError("RuleSet extract_rules must be object")

    fields = extract_rules.get("fields")
    if not isinstance(fields, list) or not fields:
        raise RuleResolverError("RuleSet extract_rules.fields missing/empty")
    for idx, field in enumerate(fields):
        if not isinstance(field, dict):
            raise RuleResolverError(f"RuleSet field[{idx}] must be object")
        key = str(field.get("key", "")).strip()
        regex = str(field.get("regex", "")).strip()
        if not key or not regex:
            raise RuleResolverError(f"RuleSet field[{idx}] requires key+regex")
        try:
            re.compile(regex)
        except re.error as e:
            raise RuleResolverError(f"RuleSet field[{idx}].regex invalid: {e}") from e

        search_from = field.get("search_from")
        if search_from is not None:
            if not isinstance(search_from, dict):
                raise RuleResolverError(f"RuleSet field[{idx}].search_from must be object")
            if "after" in search_from and "line" in search_from:
                raise RuleResolverError(f"RuleSet field[{idx}].search_from requires either after or line")
            if "after" in search_from:
                marker = str(search_from.get("after", "")).strip()
                if not marker:
                    raise RuleResolverError(f"RuleSet field[{idx}].search_from.after empty")
                try:
                    re.compile(marker)
                except re.error as e:
                    raise RuleResolverError(f"RuleSet field[{idx}].search_from.after invalid: {e}") from e
            elif "line" in search_from:
                try:
                    if int(search_from.get("line")) < 0:
                        raise RuleResolverError(f"RuleSet field[{idx}].search_from.line must be >= 0")
                except Exception as e:
                    raise RuleResolverError(f"RuleSet field[{idx}].search_from.line must be int") from e
            else:
                raise RuleResolverError(f"RuleSet field[{idx}].search_from missing after/line")

    excel_rules = data.get("excel_rules")
    if not isinstance(excel_rules, dict):
        raise RuleResolverError("RuleSet excel_rules must be object")

    filename_template = str(excel_rules.get("excel_filename_template", "")).strip()
    if not filename_template:
        raise RuleResolverError("RuleSet excel_rules.excel_filename_template missing")
    try:
        filename_template.format(assay_key="a", assay_name="b")
    except Exception as e:
        raise RuleResolverError(f"RuleSet excel_filename_template invalid: {e}") from e

    sheet_template = str(excel_rules.get("sheetname_template", "")).strip()
    if not sheet_template:
        raise RuleResolverError("RuleSet excel_rules.sheetname_template missing")
    try:
        sheet_template.format(lot_id="L")
    except Exception as e:
        raise RuleResolverError(f"RuleSet sheetname_template invalid: {e}") from e
