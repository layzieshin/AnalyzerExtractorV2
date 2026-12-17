"""Reconstruct glyphs from the frozen source, never from today's rules."""
import hashlib
import json

from src.ruleresolver.api import verifies_rule_binding
from src.extractor.api import capture_spans
from src.normalizer.api import normalize_lines
from src.parser.api import positioned_lines

from .reanalysis import _proven_block


def _lines(document):
    import fitz

    offset = 0
    for page in document:
        width, height = page.rect.width, page.rect.height
        rotation = page.rotation_matrix
        for raw, glyphs in positioned_lines(page):
            text = normalize_lines([raw])[0]
            indices = [i for i, char in enumerate(text) if not char.isspace()]
            boxes = {}
            if "".join(c for c, _ in glyphs) == "".join(text[i] for i in indices):
                for i, (_, coords) in zip(indices, glyphs):
                    rect = fitz.Rect(coords) * rotation
                    if not rect.is_empty and page.rect.contains(rect):
                        boxes[offset + i] = (rect.x0 / width, rect.y0 / height, rect.x1 / width, rect.y1 / height)
            yield page.number, offset, text, boxes
            offset += len(text) + 1
            if offset > 500_000:
                raise ValueError("review_text_limit")


def _regions(lines, left, right, base):
    regions = []
    for page, offset, text, boxes in lines:
        begin, end = max(offset, left), min(offset + len(text), right)
        if begin >= end:
            continue
        coords = [boxes.get(i) for i in range(begin, end) if not text[i-offset].isspace()]
        if not coords:
            continue
        if None in coords:
            return []
        xs, ys, xe, ye = zip(*coords)
        regions.append({"page": page, "start": begin-base, "end": end-base,
                        "x": min(xs), "y": min(ys), "w": max(xe)-min(xs), "h": max(ye)-min(ys)})
    return regions


def locate(document, proof):
    if "authoring_block" in proof:
        # Strict section already selected by the RuleSuite on these very PDF bytes.
        # Map only that entire unique block; never search for an isolated value.
        lines = list(_lines(document))
        normalized = "\n".join(line[2] for line in lines)
        block = proof["authoring_block"]
        base = normalized.find(block)
        if not block or base < 0 or normalized.rfind(block) != base:
            return {}
        return {"hits": {
            key: _regions(lines, base + start, base + end, base)
            for key, (start, end) in proof["spans"].items() if 0 <= start < end <= len(block)
        }}
    snapshot = proof["snapshot"]
    source = snapshot.get("source_provenance", snapshot)
    if (source.get("pdf_sha256") != proof["pdf_sha256"] or source.get("assay_key") != proof["assay_key"]
            or source.get("assay_block_hash") != proof["block_hash"]):
        return {}
    lines = list(_lines(document))
    normalized = "\n".join(line[2] for line in lines)
    block, verified = _proven_block(normalized, source)
    base = verified["block_start"]
    result = {"text": block, "hits": {}, "order": []}
    raw = snapshot.get("rule_source_text", "")
    if hashlib.sha256(raw.encode()).hexdigest() != snapshot.get("rule_sha256"):
        return result
    rule = json.loads(raw)
    if rule != snapshot["ruleset"] or not verifies_rule_binding(snapshot, proof["assay_key"]):
        return result
    fields = rule["extract_rules"]
    result["order"] = [field["key"] for field in fields["fields"]]
    for key, (start, end) in capture_spans(block, fields, proof["payload"]).items():
        positions = _regions(lines, base+start, base+end, base)
        if positions:
            result["hits"][key] = positions
    return result
