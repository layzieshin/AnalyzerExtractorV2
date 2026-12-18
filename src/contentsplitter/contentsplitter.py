from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass
from typing import Dict, Iterable, List, Tuple

from src.assaycandidate.api import canonical_assay_key, find_assay_candidates

from .model import AssayDescriptor, AssaySection


class ContentSplitError(RuntimeError):
    pass


_STATUS = re.compile(r"Validationskriterien\s+(?:nicht\s+)?er(?:füllt|fuellt)\b", re.IGNORECASE)


def analyzer_status(block: str) -> str:
    """Only unanimous, complete markers in this exact section count."""
    states = set()
    for marker in re.finditer(r"\bValidationskriterien\b", block, re.I):
        match = _STATUS.match(block, marker.start())
        if not match:
            return "unclear"
        states.add("failed" if "nicht" in match.group().casefold() else "passed")
    return states.pop() if len(states) == 1 else "unclear"



_PLATE_TIME = re.compile(r"Plattenname:\s*(\S.*?)\s+Zeit:\s*(\d{2}:\d{2}:\d{2})(?:\s+.*)?")
_OPERATOR_DATE = re.compile(r"Anwender:\s*(\S.*?)\s+Datum:\s*(\d{2}\.\d{2}\.\d{4})(?:\s+.*)?")


def _report_title(line: str, name: str) -> bool:
    if line == name:
        return True
    tail = line[len(name):]
    return line.startswith(name) and bool(tail[:1].isspace() and _STATUS.fullmatch(tail.strip()))


@dataclass(frozen=True)
class _Measurement:
    """Only title wrapping and status placement are layout, not measurement data."""
    status: str
    plate_time: str
    operator_date: str
    test: str


def _has_metadata(lines: list[str], end: int) -> bool:
    return (end >= 2 and bool(_PLATE_TIME.fullmatch(lines[end - 2]))
            and bool(_OPERATOR_DATE.fullmatch(lines[end - 1])))


def _report_head(lines: list[str], test_line: int, name: str) -> tuple[int, _Measurement] | None:
    """Walk back from Test through the metadata and the exact name from its .asy file."""
    if test_line < 3 or not name or not _has_metadata(lines, test_line):
        return None
    plate, operator = lines[test_line - 2:test_line]

    # Consume only contiguous title fragments, never a caption further up the page.
    start = test_line - 2
    remaining = name
    status = ""
    if _STATUS.fullmatch(lines[start - 1]):
        start -= 1
        status = lines[start]
    while remaining:
        if not start:
            return None
        start -= 1
        fragment = lines[start]
        match = _STATUS.search(fragment)
        if match:
            if status:
                return None
            status = match.group()
            if fragment.startswith(status + " "):
                fragment = fragment[len(status):].lstrip()
            elif fragment.endswith(" " + status):
                fragment = fragment[:-len(status)].rstrip()
            else:
                return None
        if fragment == remaining:
            break
        if not fragment or not remaining.endswith(" " + fragment):
            return None
        remaining = remaining[:-(len(fragment) + 1)]
    if start and _STATUS.fullmatch(lines[start - 1]):
        if status:
            return None
        start -= 1
        status = lines[start]
        if start and _STATUS.fullmatch(lines[start - 1]):
            return None
    return start, _Measurement(status, plate, operator, lines[test_line])


def _ambiguous(pages: tuple[int, ...], index: int, reason: str) -> ContentSplitError:
    page = bisect_right(pages, index)
    location = f"; page={page}" if page else ""
    return ContentSplitError(f"content_split_failed: assay_header_ambiguous; reason={reason}{location}")


def _difference(first: _Measurement, other: _Measurement) -> str:
    for pattern, before, after, labels in (
        (_PLATE_TIME, first.plate_time, other.plate_time, ("plate", "time")),
        (_OPERATOR_DATE, first.operator_date, other.operator_date, ("operator", "date")),
    ):
        if before != after:
            for label, left, right in zip(labels, pattern.fullmatch(before).groups(), pattern.fullmatch(after).groups()):
                if left != right:
                    return label
    return "status" if first.status != other.status else "metadata"


def _measurements(headers: list[dict], pages: tuple[int, ...]) -> list[dict]:
    """Only a matching physical page head can extend the current measurement."""
    results = []
    seen = set()
    for row in headers:
        start = row["start"]
        previous = results[-1] if results else None
        if previous and start == previous["start"]:
            raise _ambiguous(pages, start, "overlap")
        if row["key"] in seen:
            if previous["key"] != row["key"] or previous["name"] != row["name"]:
                raise _ambiguous(pages, start, "identity")
            first, other = previous.get("signature"), row.get("signature")
            if not first or not other:
                raise _ambiguous(pages, start, "incomplete")
            if first != other:
                raise _ambiguous(pages, start, _difference(first, other))
            if start not in pages:
                raise _ambiguous(pages, start, "repetition")
            continue
        seen.add(row["key"])
        results.append(row)
    return results


def split_assay_sections(norm_text: str, *, known_keys: Iterable[str] = (),
                         page_starts: Iterable[int] = ()) -> List[AssaySection]:
    """Resolve anchored document identity and boundaries once for proof/import.

    Display names in a ruleset are not document locators. A title and its Test
    path are one occurrence; every anchored header (also unknown IDs) bounds the
    previous section. Ambiguous identities are never silently merged.
    """
    lines = norm_text.split("\n")
    # Physical, zero-based line offsets supplied by the PDF reader. Text-only callers
    # may locate titles, but cannot attest that a duplicate is a continuation page.
    pages = tuple(sorted(page_starts))
    configured_keys = {canonical_assay_key(key) for key in known_keys}
    def is_key(raw: str) -> bool:
        return bool(re.fullmatch(r"\([0-9a-fA-F]{4}\)", raw)) or canonical_assay_key(raw) in configured_keys
    headers: list[dict] = []
    keyed_ends: set[int] = set()
    for index, raw in enumerate(lines):
        line = raw.strip()
        test = next((row for row in find_assay_candidates(line) if row.get("reason") == "test_line"), None)
        if test is not None:
            headers.append({"start": index, "name": str(test["assay_name_hint"]),
                            "key": canonical_assay_key(str(test["raw_assay_key"])),
                            "raw_key": str(test["raw_assay_key"]), "test": True})
            continue
        header = re.fullmatch(r"(.+?)\s+(\([^()\s]+\))", line)
        if header and ":" not in header.group(1) and is_key(header.group(2)):
            keyed_ends.add(index + 1)
            headers.append({"start": index, "name": header.group(1), "key": canonical_assay_key(header.group(2)),
                            "raw_key": header.group(2), "test": False})
        elif re.fullmatch(r"\([^()\s]+\)", line) and is_key(line) and index and lines[index - 1].strip():
            keyed_ends.add(index + 1)
            headers.append({"start": index - 1, "name": lines[index - 1].strip(), "key": canonical_assay_key(line),
                            "raw_key": line, "test": False})
    # A plate/operator pair without a Test is evidence of an unassigned
    # measurement, even on the last page. Keep explicitly keyed legacy reports.
    if pages:
        anchors = {row["start"] for row in headers if row["test"]}
        for end in range(2, len(lines) + 1):
            if _has_metadata(lines, end) and end not in anchors and end - 2 not in keyed_ends:
                raise _ambiguous(pages, end - 2, "orphan")
    consumed: set[int] = set()
    previous_test = -1
    for test in (row for row in headers if row["test"]):
        end = test["start"]
        corroborating = [row for row in headers if not row["test"] and previous_test < row["start"] < end
                          and row["name"] == test["name"]]
        if any(row["key"] != test["key"] for row in corroborating):
            raise _ambiguous(pages, end, "identity")
        head = _report_head(lines, end, test["name"])
        if head:
            title_start, signature = head
            if not pages and any(_report_head(lines, candidate_end, test["name"])
                   for candidate_end in range(previous_test + 4, end)):
                # A graph caption can repeat the name. An earlier title with its own
                # plate/time/operator/date is measurement evidence, not a caption.
                raise _ambiguous(pages, end, "orphan")
            if corroborating and not (len(corroborating) == 1 and (
                    corroborating[0]["start"] == title_start - 1 or
                    (corroborating[0]["start"] == title_start - 2
                     and lines[title_start - 1].strip() == corroborating[0]["raw_key"]))):
                raise _ambiguous(pages, end, "overlap")
            # Adjacent metadata identifies the true title even if an earlier graph
            # caption repeats the assay name between the two Test lines.
            titles = [title_start]
        else:
            # Never rescue a contradictory PDF head with a distant chart title.
            if pages and _has_metadata(lines, end) and not (corroborating and end - 2 in keyed_ends):
                raise _ambiguous(pages, end, "title")
            page_number = bisect_right(pages, end)
            first = max(previous_test + 1, pages[page_number - 1] if page_number else 0)
            titles = [index for index in range(first, end)
                      if _report_title(lines[index].strip(), test["name"])]
        if len(corroborating) > 1 or len(titles) > 1:
            raise _ambiguous(pages, end, "overlap")
        if corroborating:
            test["start"] = corroborating[0]["start"]
            consumed.add(id(corroborating[0]))
        elif titles:
            test["start"] = titles[0]
        if bisect_right(pages, test["start"]) != bisect_right(pages, end):
            raise _ambiguous(pages, end, "page_break")
        if head:
            test["signature"] = signature
        if any(test["start"] < row["start"] < end and row is not test and id(row) not in consumed for row in headers):
            raise _ambiguous(pages, end, "overlap")
        previous_test = end
    headers = sorted((row for row in headers if id(row) not in consumed), key=lambda row: row["start"])
    headers = _measurements(headers, pages)
    offsets, cursor = [], 0
    for line in lines:
        offsets.append(cursor)
        cursor += len(line) + 1
    sections = []
    for index, header in enumerate(headers):
        start = offsets[header["start"]]
        end = offsets[headers[index + 1]["start"]] if index + 1 < len(headers) else len(norm_text)
        raw = norm_text[start:end]
        start += len(raw) - len(raw.lstrip())
        block = raw.strip()
        if not block:
            raise ContentSplitError("content_split_failed: assay_block_empty")
        sections.append(AssaySection(header["key"], header["name"], header["raw_key"], start, start + len(block), block))
    return sections


def split_by_assay_keys(norm_text: str, assay_keys: List[str]) -> Dict[str, str]:
    if not assay_keys:
        raise ContentSplitError("content_split_failed: no assay_keys provided")

    occ: List[Tuple[int, str]] = []
    for key in assay_keys:
        pos = norm_text.find(key)
        if pos == -1:
            raise ContentSplitError(f"content_split_failed: key not found: {key}")
        occ.append((pos, key))

    occ.sort(key=lambda x: x[0])
    blocks: Dict[str, str] = {}
    for i, (pos, key) in enumerate(occ):
        start = pos
        end = occ[i + 1][0] if i + 1 < len(occ) else len(norm_text)
        block = norm_text[start:end].strip()
        if not block:
            raise ContentSplitError(f"content_split_failed: empty block for {key}")
        blocks[key] = block

    if set(blocks.keys()) != set(assay_keys):
        raise ContentSplitError("content_split_failed: mismatch keys vs blocks")
    return blocks


class ContentSplitter:

    # Legacy (temporary)
    def split_by_assay_name(self, norm_text: str, assay_names: List[str]) -> Dict[str, str]:
        if not assay_names:
            raise ContentSplitError("content_split_failed: no assay_names provided")

        occ: List[Tuple[int, str]] = []
        for name in assay_names:
            pos = norm_text.find(name)
            if pos == -1:
                raise ContentSplitError(f"content_split_failed: assay_name not found: {name}")
            occ.append((pos, name))

        occ.sort(key=lambda x: x[0])
        blocks: Dict[str, str] = {}
        for i, (pos, name) in enumerate(occ):
            start = pos
            end = occ[i + 1][0] if i + 1 < len(occ) else len(norm_text)
            block = norm_text[start:end].strip()
            if not block:
                raise ContentSplitError(f"content_split_failed: empty block for assay_name {name}")
            blocks[name] = block

        if set(blocks.keys()) != set(assay_names):
            raise ContentSplitError("content_split_failed: mismatch assay names vs blocks")
        return blocks

    # NEW (final mechanism)
    def split_by_assay_name_and_key(self, norm_text: str, assays: List[AssayDescriptor]) -> Dict[str, str]:
        if not assays:
            raise ContentSplitError("content_split_failed: no assays provided")

        # Determine validated starts (case-sensitive)
        starts: List[Tuple[int, AssayDescriptor]] = []
        for a in assays:
            if not a.assay_name or not a.assay_key:
                raise ContentSplitError("content_split_failed: assay descriptor missing assay_name/assay_key")

            start = norm_text.find(a.assay_name)  # case-sensitive
            if start == -1:
                raise ContentSplitError(f"content_split_failed: assay_name not found: {a.assay_name}")

            # Validation: key must occur after start
            if norm_text.find(a.assay_key, start) == -1:
                raise ContentSplitError(
                    f"content_split_failed: assay_key {a.assay_key} not found after assay_name {a.assay_name}"
                )

            starts.append((start, a))

        # Multi-assay: sort by start positions and cut blocks
        starts.sort(key=lambda x: x[0])

        blocks: Dict[str, str] = {}
        for i, (start, a) in enumerate(starts):
            end = starts[i + 1][0] if i + 1 < len(starts) else len(norm_text)
            block = norm_text[start:end].strip()
            if not block:
                raise ContentSplitError(f"content_split_failed: empty block for assay_key {a.assay_key}")
            blocks[a.assay_key] = block

        # Ensure 1:1 mapping by assay_key
        if set(blocks.keys()) != {a.assay_key for a in assays}:
            raise ContentSplitError("content_split_failed: mismatch assay_keys vs blocks")
        return blocks
