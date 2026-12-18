from __future__ import annotations

from src.ruleresolver.api import RuleSet
from .extractor import ExtractionError, Extractor, AssayRecord

__all__ = ["AssayRecord", "ExtractionError", "extract_record", "capture_spans", "inspect_fields"]


def inspect_fields(text: str, extract_rules: dict) -> list[dict]:
    """Collect ambiguity alongside the unchanged productive search and offsets."""
    fields = []
    try:
        Extractor()._extract_fields(text, extract_rules, inspection=fields)
    except ExtractionError as exc:
        if not exc.missing_fields:
            raise
    return fields


def capture_spans(text: str, extract_rules: dict, payload: dict) -> dict[str, tuple[int, int]]:
    """Replay the same field searches. Never infer a position from a stored value."""
    spans = {}
    keys = [field["key"] for field in extract_rules["fields"]]
    if len(set(keys)) != len(keys):
        return {}
    try:
        Extractor()._extract_fields(text, extract_rules, spans=spans)
    except ExtractionError as exc:
        if not exc.missing_fields:
            return {}
    return {key: (start, end) for key, (start, end) in spans.items()
            if text[start:end] == payload.get(key)}

def extract_record(assay_text: str, ruleset: RuleSet, device_id: str = "DEFAULT_DEVICE", *, failure_review=False) -> AssayRecord:
    """Public API (Extractor)

    Contract:
    - Extract one assay-specific record from assay_text using ruleset.
    - Must produce lot_id and dedupe_key.
    - Default Dedupe V2: device_id|PLATTE|DATUM|ZEIT|TEST.
    """
    return Extractor().extract_record(assay_text, ruleset, device_id=device_id, failure_review=failure_review)
