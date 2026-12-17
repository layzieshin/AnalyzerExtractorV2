from dataclasses import dataclass
from typing import Dict, Any

@dataclass(frozen=True)
class RuleSet:
    assay_key: str
    ruleset_file: str
    data: Dict[str, Any]
    source_text: str = ""
    source_sha256: str = ""
    # assay_key identifies the measurement, not necessarily the shared source.
    binding: dict | None = None

    @property
    def primary_assay_key(self) -> str:
        return self.data.get("assay_key", self.assay_key)
