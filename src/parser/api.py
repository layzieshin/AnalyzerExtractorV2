from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List

from .model import ParsedDocument, ParsedPage
from .parser import Parser

def parse(pdf_path: str) -> ParsedDocument:
    """Public API (Parser)

    Contract:
    - Positional / line-based PDF extraction using PyMuPDF.
    - Deterministic.
    - No normalization.
    """
    return Parser().parse(pdf_path)


def positioned_lines(page):
    """Yield the ordinary parser lines and a parallel stream of non-space glyphs.

    Called inside a bounded preview worker only. Preserve the existing parser's
    ordering and gap policy. Discard geometry if the two MuPDF views diverge.
    """
    from .parser import MIN_PRINTABLE_CHARS
    parser = Parser()
    fragments = parser._extract_fragments(page)
    spans = [span for block in page.get_text("rawdict")["blocks"] if block["type"] == 0
             for line in block["lines"] for span in line["spans"] if span["chars"]]
    mapping = {}
    if len(fragments) == len(spans):
        for frag, span in zip(fragments, spans):
            if (tuple(span["bbox"]) == (frag.x0, frag.y0, frag.x1, frag.y1)
                    and "".join(c["c"] for c in span["chars"]) == frag.text):
                mapping[id(frag)] = [(c["c"], c["bbox"]) for c in span["chars"] if not c["c"].isspace()]
    for cluster in parser._cluster_fragments_into_lines(fragments):
        text = parser._join_line_fragments(cluster)
        if len(text.strip()) >= MIN_PRINTABLE_CHARS:
            glyphs = [pair for frag in cluster for pair in mapping.get(id(frag), ())]
            yield text, glyphs
