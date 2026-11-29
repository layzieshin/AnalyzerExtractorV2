from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import List

from .normalizer import Normalizer


def normalize_lines(lines: List[str]) -> List[str]:
    """Public API (Normalizer)

    Contract:
    - Reduce whitespace within each line.
    - Preserve line breaks (line count unchanged).
    """
    return Normalizer().normalize_lines(lines)


def normalize_pages(pages: Iterable[Sequence[str]]) -> tuple[list[str], tuple[int, ...]]:
    """Keep the legacy normalized text while recording line starts of nonempty PDF pages."""
    lines: list[str] = []
    starts: list[int] = []
    for page in pages:
        if page:
            starts.append(len(lines))
            lines.extend(page)
    return normalize_lines(lines), tuple(starts)
