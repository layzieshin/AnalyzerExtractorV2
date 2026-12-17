from __future__ import annotations

import json
from typing import Dict, List, Tuple

from src.assaycandidate.api import assay_bindings
from src.contentsplitter.api import AssaySection

from .model import AssayMatch



class AssayChooserError(RuntimeError):
    pass


class AssayChooser:
    def detect_assays(self, norm_text: str, rules_index_path: str, *, sections: List[AssaySection] | None = None,
                      index_bytes: bytes | None = None) -> List[AssayMatch]:
        try:
            index = json.loads(index_bytes.decode("utf-8") if index_bytes is not None else Path(rules_index_path).read_text(encoding="utf-8"))
        except Exception as e:
            raise AssayChooserError(f"Cannot read index.json: {e}") from e

        try:
            configured = {k: raw for k, (raw, _) in assay_bindings(index).items()}
        except ValueError as exc:
            raise AssayChooserError(str(exc)) from exc
        keys = list(configured.values())
        if not keys:
            raise AssayChooserError("index.json contains no assay_key entries")

        if sections is not None:
            return [AssayMatch(assay_key=configured[section.assay_key], occurrence_index=1)
                    for section in sections if section.assay_key in configured]

        hits: List[Tuple[int, str]] = []
        for key in keys:
            pos = norm_text.find(key)
            if pos != -1:
                hits.append((pos, key))

        # keep first occurrence per key
        first: Dict[str, int] = {}
        for pos, key in sorted(hits, key=lambda x: x[0]):
            if key not in first:
                first[key] = pos

        ordered = sorted(first.items(), key=lambda x: x[1])
        return [AssayMatch(assay_key=k, occurrence_index=1) for k, _ in ordered]


from pathlib import Path
