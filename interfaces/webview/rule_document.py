"""Display the strict RuleSuite block and its capture spans, never a generic file reader."""
import re
from pathlib import Path

from .review import RequestError, _png


class RuleDocument:
    def __init__(self, rules, draft, path):
        self.rules = rules
        source = rules.get_assay_text(path, draft.data["assay_key"], draft.data["assay_name"],
                                      draft_path=draft.path)
        self.path = source["pdf_path"]
        self.digest = source["source_sha256"]
        self.text = source["assay_block"]
        self.file = Path(path).name

    def page(self, index, spans=None):
        page = self.rules.render_rule_pdf_page(self.path, expected_sha256=self.digest,
            page_index=index, zoom=2, authoring_block=self.text, spans=spans)["page"]
        return {"page": _png(page), "hits": (page.review or {}).get("hits", {})}

    def show(self, path, group=1):
        rows = self.rules.locate_fields(path, self.text, group=group)["results"] if self.text else []
        spans = {r["key"]: r["span"] for r in rows if r.get("matched") and r.get("span")}
        return {"text": self.text, "file": self.file, "rows": rows, **self.page(0, spans)}

    def suggest(self, start, end):
        text = self.text
        if not (type(start) is int and type(end) is int and 0 <= start < end <= len(text)):
            raise RequestError("Bitte einen Wert im Text auswählen.")
        value = text[start:end]
        if "\n" in value or not value.strip():
            raise RequestError("Bitte einen Wert innerhalb einer Zeile auswählen.")
        left = text.rfind("\n", 0, start) + 1
        line = text[left:].split("\n", 1)[0]
        index = text.count("\n", 0, start)
        pos = dict(selection_start=start-left, selection_end=end-left)
        return {"builder": self.rules.suggest_builder_spec_from_selection(line, value, **pos, line_index=index),
                "suggestion": self.rules.suggest_regex_from_selection(line, value, **pos),
                "line": index, "value": value, "marker": re.escape(value.strip()),
                "previous": re.escape(text[:left].splitlines()[-1].strip()) if index else ""}

    def test(self, regex, search, group=1):
        if not self.text:
            raise RequestError("Kein eindeutig erkannter Assayabschnitt vorhanden.")
        return self.rules.test_regex(self.text, regex, group=group, search_from=search)
