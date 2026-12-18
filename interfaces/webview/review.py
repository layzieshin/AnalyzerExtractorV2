"""Serialize only the queue and the currently selected run. No client-supplied paths or identities."""
import base64
import json
import struct
import uuid
import zlib

from src.application.api import PdfPreviewError


class RequestError(Exception):
    """A message safe to display in the local client."""


def _id():
    return uuid.uuid4().hex


def _png(page):
    # Reuse the bounded RGB preview without pulling MuPDF into the UI process.
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    w, h = page.width, page.height
    stride = 3 * w
    rgb = page.image_data[-stride*h:]
    rows = b"".join(b"\0" + rgb[i:i+stride] for i in range(0, len(rgb), stride))
    header = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    image = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows, 2)) + chunk(b"IEND", b"")
    return {"src": "data:image/png;base64," + base64.b64encode(image).decode(),
            "number": page.page_index, "count": page.page_count, "width": w, "height": h}


def _entry(key, case):
    values = {field.field_key: field.value for field in case.fields}
    return {"id": key, "assay": case.assay_name, "file": case.file_name, "device": case.device_id,
            "lot": case.lot_id, "plate": values.get("PLATTE", ""), "date": values.get("DATUM", ""),
            "time": values.get("ZEIT", ""), "pending": bool(case.comparison),
            "analyzer": case.analyzer_status}


def _comparison(diff):
    if not diff:
        return None
    details = {"lot_id": "Charge", "device_id": "Gerät", "revision_id": "Revision",
               "created_by": "Erstellt von", "created_at": "Erstellt am", "rule_sha256": "Regel-SHA"}
    return {"keep": diff.can_keep_old, "accept": diff.can_accept_new, "error": diff.error,
            "details": [{"name": details[m.field_key], "old": json.loads(m.old_value) if m.old_value else "",
                         "new": json.loads(m.new_value) if m.new_value else ""}
                        for m in diff.metadata if m.field_key in details]}


def _blocker(case):
    if case.validation_ambiguous or case.revision_error or case.current_validation:
        return "Validierungsstand unklar oder bereits abgeschlossen. Bitte aktualisieren."
    return case.activation_blocked_reason


class _PreviewScope:
    """Unserialized lifetime of one open review, independent of its ticket."""


class Review:
    def __init__(self, results, initials):
        self.results = results
        self.initials = initials
        self.entries = {}
        self.ticket = ""
        self.case = None
        self._preview_scope = None

    def _fresh(self, case):
        current = self.results.get_validation_case(case.report_id, case.run_id, store_path=case.store_path)
        if (case.selection_token != current.selection_token or case.fields != current.fields
                or case.comparison != current.comparison or current.current_validation or current.failure_review
                or case.analyzer_status != current.analyzer_status):
            self.ticket = ""
            raise RequestError("Messung geändert. Bitte die Arbeitsliste aktualisieren.")
        return current

    def _open(self, key):
        self._preview_scope = None
        self.ticket = ""
        if not isinstance(key, str) or key not in self.entries:
            raise RequestError("Bitte die Arbeitsliste aktualisieren.")
        case = self.case = self._fresh(self.entries[key])
        self.key = key
        self.progress = [0]
        self.blocked = _blocker(case)
        page = None
        evidence = {}
        try:
            if not case.revision_error:
                self._preview_scope = _PreviewScope()
                rendered = self.results.render_validation_page(case, 0, evidence=True, _preview_scope=self._preview_scope)
                page = _png(rendered)
                evidence = rendered.review or {}
        except PdfPreviewError:
            self._preview_scope = None
            self.blocked = "Original-PDF nicht nachweisbar oder nicht lesbar. Bitte Quelle prüfen und aktualisieren."
        if case.comparison:
            rows = {f.field_key: {"key": f.field_key, "value": f.old_value, "next": f.new_value,
                                  "changed": f.changed} for f in case.comparison.fields}
        else:
            rows = {f.field_key: {"key": f.field_key, "value": f.value} for f in case.fields}
        for missing in case.missing_fields:
            rows.setdefault(missing, {"key": missing, "value": ""})
        self.fields = list(dict.fromkeys(k for k in [*evidence.get("order", []), *rows] if k in rows))
        self.incomplete = not rows or (case.analyzer_status != "failed" and
            (case.missing_fields or any(not row["value"].strip() for row in rows.values())))
        self.ticket = _id()
        return {**_entry(key, case), "ticket": self.ticket, "page": page, "text": evidence.get("text", ""),
                "hits": evidence.get("hits", {}), "rows": [rows[k] for k in self.fields],
                "revision": case.revision_id, "compare": _comparison(case.comparison), "blocked": self.blocked,
                "incomplete": bool(self.incomplete)}

    def handle(self, action, args):
        try:
            return self._handle(action, args)
        except Exception:
            self._preview_scope = None
            raise

    def _handle(self, action, args):
        if action == "queue":
            self._preview_scope = None
            self.ticket = ""
            self.entries = {}
            if not self.results.get_store_status().available:
                raise RequestError("Kein Ergebnisspeicher verfügbar. Bitte im Hauptprogramm einrichten.")
            self.entries = {_id(): case for case in self.results.list_open_validation_cases()}
            return [_entry(k, c) for k, c in self.entries.items()]
        if action == "open":
            return self._open(args.get("id"))
        if not self.ticket or args.get("ticket") != self.ticket:
            raise RequestError("Ansicht veraltet. Bitte erneut öffnen.")
        case = self._fresh(self.case)
        if action == "page":
            index = args.get("page")
            if type(index) is not int:
                raise RequestError("Ungültige Seite.")
            return _png(self.results.render_validation_page(case, index, _preview_scope=self._preview_scope))
        if self.blocked or _blocker(case):
            raise RequestError("Fall ist gesperrt. Bitte aktualisieren.")
        if action in ("analyze", "keep_old", "accept_new"):
            self._preview_scope = None
            if action == "analyze":
                item = self.results.reanalyze_selected_cases([case], self.initials, request_id=_id()).items[0]
                if item.revision_id is None:
                    raise RequestError("Neuanalyse nicht möglich. Bitte Quelle und Regel prüfen.")
            else:
                diff = case.comparison
                if not diff or not (diff.can_keep_old if action == "keep_old" else diff.can_accept_new):
                    raise RequestError("Diese Revision kann nicht übernommen werden.")
                self.results.choose_reanalysis_result(case, action, self.initials, request_id=_id())
            self.ticket = ""
            self.entries[self.key] = self.results.get_validation_case(case.report_id, case.run_id, store_path=case.store_path)
            return self._open(self.key)
        if action == "back" and len(self.progress) > 1:
            self.progress.pop()
        elif action == "confirm" and not case.comparison and not self.incomplete:
            start = self.progress[-1]
            keys = args.get("keys")
            if not isinstance(keys, list) or not keys or keys != self.fields[start:start+len(keys)]:
                raise RequestError("Feldgruppe stimmt nicht mehr überein.")
            end = start + len(keys)
            if args.get("final") is not (end == len(self.fields)):
                raise RequestError("Bitte Feldgruppe erneut prüfen.")
            if end == len(self.fields):
                comment = args.get("comment", "")
                if not isinstance(comment, str) or len(comment) > 1000:
                    raise RequestError("Kommentar zu lang.")
                reason = args.get("failureReason")
                if case.analyzer_status == "failed" and reason != "":
                    raise RequestError("Analysenlauf fehlgeschlagen. Als gesehen bestätigen.")
                if reason is not None and (not isinstance(reason, str) or
                        case.analyzer_status != "failed" and (case.analyzer_status != "passed" or not reason.strip())):
                    raise RequestError("Gerätestatus und Ausschlussgrund prüfen.")
                try:
                    self.results.validate_report_run(case.report_id, case.run_id, self.initials, comment,
                        expected_selection_token=case.selection_token, store_path=case.store_path, request_id=self.ticket,
                        require_verified_pdf=True, **({"failure_reason": reason} if reason is not None else {}))
                except PdfPreviewError as exc:
                    self.ticket = ""
                    raise RequestError("Original-PDF nicht nachweisbar. Bitte Quelle prüfen und aktualisieren.") from exc
                del self.entries[self.key]
                self._preview_scope = None
                self.ticket = ""
                return {"saved": True}
            self.progress.append(end)
        else:
            raise RequestError("Diese Aktion ist derzeit nicht möglich.")
        self.ticket = _id()
        return {"ticket": self.ticket, "start": self.progress[-1]}
