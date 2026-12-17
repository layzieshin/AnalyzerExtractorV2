"""Display the strict RuleSuite block and its capture spans, never a generic file reader."""
import re
from collections import OrderedDict
from threading import Lock, Thread
from pathlib import Path

from src.application.api import PdfPreviewError

from .review import RequestError, _png


class RuleDocument:
    def __init__(self, rules, draft, path):
        self.rules = rules
        source = rules.get_assay_text(path, draft.data["assay_key"], draft.data["assay_name"],
                                      draft_path=draft.path)
        self.path = source["pdf_path"]
        self.digest = source["source_sha256"]
        self.text = source["assay_block"]
        self.identity = source.get("identity")
        self.text_hint = source.get("text_hint", "")
        self.file = Path(path).name
        self._pages = OrderedDict()
        self._lock = Lock()
        self._worker = self._loading = None

    # Cache only encoded images, never search results or field positions.
    # This object is scoped to one selected PDF and one editor.
    def _remember(self, image):
        index = image["number"]
        with self._lock:
            self._pages[index] = image
            self._pages.move_to_end(index)
            while len(self._pages) > 4 or sum(len(p["src"]) for p in self._pages.values()) > 24 * 1024 * 1024:
                self._pages.popitem(last=False)

    def _render(self, index, spans=None):
        page = self.rules.render_rule_pdf_page(self.path, expected_sha256=self.digest,
            page_index=index, zoom=2, authoring_block=self.text, spans=spans)["page"]
        image = _png(page)
        self._remember(image)
        return image, (page.review or {}).get("hits", {})

    def _ahead(self, index):
        try:
            self._render(index)
        except (PdfPreviewError, OSError, ValueError, RuntimeError):
            # Speculation is optional. A real request must retry through the verified renderer.
            pass

    def _prepare_next(self, image):
        target = image["number"] + 1
        if target >= image["count"]:
            return
        with self._lock:
            if target in self._pages or (self._worker and self._worker.is_alive()):
                return
            self._loading = target
            # Finish bounded rendering before multiprocessing's exit hook touches the
            # same process handle. A daemon thread could race its own process.close().
            self._worker = Thread(target=self._ahead, args=(target,), daemon=False, name="rule-pdf-next")
            self._worker.start()

    def page(self, index, spans=None):
        if type(index) is not int or index < 0:
            raise RequestError("Ungültige PDF-Seite.")
        image = None
        hits = {}
        if spans is None:
            if self._loading == index and self._worker:
                self._worker.join(timeout=9)
                if self._worker.is_alive():
                    raise PdfPreviewError("Die PDF-Vorschau hat das Zeitlimit überschritten.")
            with self._lock:
                image = self._pages.get(index)
                if image is not None:
                    self._pages.move_to_end(index)
        if image is None:
            image, hits = self._render(index, spans)
        else:
            self.rules.verify_rule_pdf_source(self.path, expected_sha256=self.digest)
        self._prepare_next(image)
        return {"page": image, "hits": hits}

    def show(self, path, group=1):
        rows = self.rules.locate_fields(path, self.text, group=group)["results"] if self.text else []
        spans = {r["key"]: r["span"] for r in rows if r.get("matched") and r.get("span")}
        return {"text": self.text, "textHint": self.text_hint, "file": self.file, "rows": rows,
                "identity": self.identity, **self.page(0, spans)}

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
