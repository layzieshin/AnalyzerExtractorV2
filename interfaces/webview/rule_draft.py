"""State of one editor in one authenticated WebView session."""
from pathlib import Path
from uuid import uuid4

from src.application.api import PdfPreviewError
from src.rulesuite.api import RuleSuiteError

from .review import RequestError
from .rule_document import RuleDocument


class Draft:
    def __init__(self, rules, path):
        self.rules = rules
        self.path = path
        self.undo = []
        self.keys = ()
        self.redo = []
        self.document = self.proof = None
        self.assignment = None
        self.secondary = None
        self._refresh()

    def _refresh(self):
        self.ticket = uuid4().hex
        self.revision = self.rules.draft_content_revision(self.path)
        self.data = self.rules.load_draft(self.path)
        self.key = self.data["assay_key"]
        if self.key not in self.keys:
            self.keys = self.rules.manufacturer_keys(self.key)
        self.check(self.ticket)

    def check(self, ticket):
        if ticket != self.ticket or self.rules.draft_content_revision(self.path) != self.revision:
            raise RequestError("Der Entwurf wurde geändert. Bitte neu öffnen.")

    def present(self, note=""):
        preview = None
        if self.document:
            try:
                preview = self.document.show(self.path)
            except (PdfPreviewError, OSError, ValueError, RuleSuiteError, RuntimeError):
                # Rendering is optional. A committed edit and its new ticket remain usable.
                self.document = self.proof = None
                note = (note + " Die Vorschau ist nicht mehr aktuell. Bitte PDF neu laden.").strip()
        return {"ticket": self.ticket, "data": self.data, "undo": bool(self.undo), "redo": bool(self.redo),
                "note": note, "document": preview, "keys": self.keys, "secondaryFile": self.secondary_file}

    @property
    def secondary_file(self):
        return Path(self.secondary[0]).name if self.secondary else ""

    def change(self, action, args):
        rules = self.rules
        self.proof = self.assignment = None
        old_name = self.data["assay_name"]
        if action in ("ruleUndo", "ruleRedo"):
            stack, other = (self.undo, self.redo) if action == "ruleUndo" else (self.redo, self.undo)
            if not stack:
                raise RequestError("Keine weitere Änderung.")
            rules.restore_draft_snapshot(self.path, stack[-1], expected_revision=self.revision)
            stack.pop()
            other.append(self.data)
        else:
            with rules.edit_revision(self.path, self.revision) as path:
                key = args.get("key")
                if action in ("ruleAdd", "ruleReplace"):
                    form = args["form"]
                    values = dict(key=form["key"], regex=form["regex"], required=form["required"],
                                  search_from=form["search"], excel_column=form["column"] or None,
                                  dedupe_member=form["dedupe"])
                    if action == "ruleAdd":
                        rules.add_field(path, **values)
                    else:
                        rules.replace_field(path, key, **values)
                elif action == "ruleRemove":
                    rules.remove_field(path, key)
                elif action == "ruleDuplicate":
                    rules.duplicate_field(path, key, args["newKey"])
                elif action == "ruleMove":
                    rules.move_field(path, key, args["direction"], target_index=args.get("targetIndex"))
                elif action == "ruleMeta":
                    rules.update_draft_meta(path, assay_key=self.key, assay_name=args["name"],
                        lot_regex=args["lot"], excel_filename_template=args["filename"],
                        sheetname_template=args["sheet"])
                elif action == "ruleSync":
                    rules.sync_column_mapping_from_fields(path)
                else:
                    raise RequestError("Unbekannte Feldaktion.")
            self.undo = [*self.undo[-39:], self.data]
            self.redo.clear()
        self._refresh()
        if self.document and old_name != self.data["assay_name"]:
            # The edit is already committed. Never leave a stale ticket or
            # a name-based suggestion from the previous draft on screen.
            try:
                self.document = RuleDocument(self.rules, self, self.document.path)
            except (PdfPreviewError, OSError, ValueError, RuleSuiteError, RuntimeError):
                self.document = None
                return self.present("Entwurf gespeichert. Bitte Test-PDF neu laden.")
        if action == "ruleMove":
            # Only order changed. The displayed PDF, hit geometry and unsaved form stay in the editor.
            return {"ticket": self.ticket, "undo": bool(self.undo), "redo": bool(self.redo),
                    "order": [field["key"] for field in self.data["extract_rules"]["fields"]]}
        return self.present("Entwurf gespeichert.")

    def assign(self, args, confirm):
        doc = self.document
        if not doc or not doc.identity:
            raise RequestError("Bitte eine PDF mit neuer Kennung laden.")
        pending, self.assignment = self.assignment, None
        target = next((row for row in doc.identity["targets"] if row["key"] == args.get("target")), None)
        if not target:
            raise RequestError("Bitte eine passende aktive Regel auswählen.")
        if confirm and (not pending or pending[:2] != (args.get("confirmation"), target["key"])
                        or args.get("confirm") is not True):
            raise RequestError("Bitte die Zuordnung erneut prüfen und bestätigen.")
        self.proof = None
        try:
            result = self.rules.check_editor_assignment(
                identity=doc.identity, target=target, pdf_path=doc.path, pdf_sha256=doc.digest, section=doc.text,
                confirmation=pending[2] if confirm else None)
        except RuleSuiteError as exc:
            raise RequestError(str(exc)) from exc
        if not confirm:
            if result["ok"]:
                self.assignment = uuid4().hex, target["key"], result["token"]
            return {"ok": result["ok"], "reports": result["reports"],
                    "confirmation": self.assignment[0] if self.assignment else None}
        self.keys = self.rules.manufacturer_keys(self.key)
        self.ticket = uuid4().hex
        if doc.identity["key"] not in self.keys:
            self.document = None
            return self.present("Kennung zugeordnet. Zum Bearbeiten die gewählte Zielregel öffnen.")
        doc.identity = None
        return self.present("Kennung zugeordnet. Der Entwurf wurde nicht aktiviert.")

    def test_draft(self):
        doc = self.document
        self.proof = None
        if not doc or not doc.text:
            raise RequestError("Bitte zuerst eine passende Test-PDF laden.")
        if doc.identity:
            raise RequestError("Bitte zuerst die neue Kennung zuordnen oder eine eigene Variante anlegen.")
        proof = self.rules.create_authoring_proof(self.key, self.path, doc.path, secondary_pdf=self.secondary)
        self.check(self.ticket)
        if proof["primary"].get("sha256") != doc.digest:
            raise RequestError("Die Test-PDF wurde geändert. Bitte neu laden.")
        diff = self.rules.diff_draft_vs_active(self.key, self.path)
        if proof["status"] == "ready":
            self.proof = proof
        def display(part):
            return {"status": part["status"], "file": Path(part.get("path", "")).name,
                    "data": part.get("data", {}), "missing": part.get("missing_fields", []),
                    "message": part.get("message") or part.get("error_code") or part.get("error", "")}
        return {"ready": bool(self.proof), "primary": display(proof["primary"]), "secondaryFile": self.secondary_file,
                "secondary": display(proof["secondary"]), "errors": proof["errors"],
                "attempt": proof["attempt_id"], "mode": diff["mode"], "changes": diff["changes"]}

    def handle(self, action, args, selection):
        self.check(args.get("ticket"))
        doc = self.document
        if action in ("ruleSecondaryPdf", "ruleSecondaryAuto"):
            if action == "ruleSecondaryPdf" and not selection:
                return None
            self.secondary = self.rules.select_secondary_pdf(selection[0]) if action == "ruleSecondaryPdf" else None
            self.proof = self.assignment = None
            self.ticket = uuid4().hex
            return {"ticket": self.ticket, "secondaryFile": self.secondary_file}
        if action == "rulePdf":
            if not selection:
                return None
            self.proof = self.assignment = None
            self.document = RuleDocument(self.rules, self, selection[0])
            self.ticket = uuid4().hex
            return self.present()
        if action in ("ruleAssignmentCheck", "ruleAssignmentConfirm"):
            return self.assign(args, action == "ruleAssignmentConfirm")
        if action == "ruleBuild":
            result = self.rules.build_regex_from_builder_spec(args["spec"])
            search = (result["proposed_search_from"] if args.get("useSearch") else None) or args.get("existing")
            result["test"] = doc.test(result["regex"], search) if doc and doc.text else None
            return result
        if action == "ruleStructure":
            return self.rules.validate_draft(self.path)
        if action == "ruleDiff":
            return self.rules.diff_draft_vs_active(self.key, self.path)
        if action == "ruleProof":
            return self.test_draft()
        if action == "ruleActivate":
            if not self.proof or args.get("attempt") != self.proof["attempt_id"] or args.get("confirm") is not True:
                raise RequestError("Bitte den aktuellen Entwurf prüfen und die Aktivierung bestätigen.")
            verified = self.rules.verify_authoring_proof(self.key, self.path)
            receipt = verified.get("proof", {})
            if not verified["ok"] or any(receipt.get(k) != self.proof[k] for k in ("attempt_id", "proof_sha256")):
                raise RequestError("Der Nachweis ist nicht mehr aktuell. Bitte erneut prüfen.")
            self.rules.activate_draft(self.key, self.path, assay_name=self.data["assay_name"],
                authoring_proof=receipt, expected_mode=self.proof["activation_baseline"]["mode"])
            self.proof = None
            return {"activated": True}
        if action in {"ruleSuggest", "rulePage", "ruleTest", "ruleBatch"}:
            if not doc:
                raise RequestError("Bitte zuerst eine Test-PDF laden.")
            if action == "ruleSuggest":
                return doc.suggest(args["start"], args["end"])
            if action == "rulePage":
                return doc.page(args["page"])["page"]
            group = args.get("group", 1)
            if group not in (0, 1, 2, 3):
                raise RequestError("Ungültige Testgruppe.")
            if action == "ruleTest":
                return doc.test(args["regex"], args["search"], group)
            return self.rules.locate_fields(self.path, doc.text, group=group)
        return self.change(action, args)
