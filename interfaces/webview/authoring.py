"""Session-local inventory capabilities; never accept filesystem paths from the client."""
from pathlib import Path
from uuid import uuid4

from src.rulesuite.api import AuthoringReadinessError, RuleSuiteError
from .review import RequestError
from .rule_document import RuleDocument
from .rule_draft import Draft


class Studio:
    def __init__(self, rules):
        self.rules = rules
        self.entries = {}
        self.draft = self.discovery = self.pending = None

    def inventory(self):
        self.draft = self.discovery = self.pending = None
        self.entries = {uuid4().hex: r for r in self.rules.list_inventory()}
        return [{"id": key, "kind": r.kind, "type": r.display_type, "name": r.assay_name,
                 "keys": list(r.manufacturer_keys),
                 "key": r.assay_key, "fields": r.field_count, "valid": r.valid, "error": r.error,
                 "file": Path(r.path).name, "modified": r.modified_at, "sha": r.sha256}
                for key, r in self.entries.items()]

    def open(self, path, pdf="", message=""):
        target = Path(path).resolve()
        expected = (self.rules.project_root / "rules" / "drafts").resolve()
        if target.parent != expected or not target.name.endswith(".draft.json") or not target.is_file():
            raise RequestError("Ungültiges Entwurfsziel.")
        self.entries.clear()
        self.pending = None
        self.draft = Draft(self.rules, str(target))
        if pdf:
            try:
                self.draft.document = RuleDocument(self.rules, self.draft, pdf)
            except (OSError, RuntimeError, ValueError, RuleSuiteError):
                message = "Bitte die Test-PDF erneut laden."
        return self.draft.present(message)

    def _selected(self, key):
        selected = self.entries.get(key)
        if not selected or selected not in self.rules.list_inventory():
            raise RequestError("Auswahl veraltet. Bitte die Liste aktualisieren.")
        return selected

    def _prepare(self, row, operation):
        allowed = {"deactivate": ("active",), "trash": ("draft", "inactive"),
                   "discard": ("draft",), "delete": ("draft",)}
        if row.kind not in allowed.get(operation, ()):
            raise RequestError("Unzulässige Aktion.")
        proof = self.rules.prepare_draft_discard(row.path) if operation == "discard" else None
        self.pending = uuid4().hex, row, operation, proof
        return {"confirmation": self.pending[0]}

    def _confirm(self, row, token):
        if not self.pending or self.pending[:2] != (token, row):
            raise RequestError("Bitte die Aktion erneut bestätigen.")
        _, _, action, receipt = self.pending
        self.pending = None
        if action == "discard":
            self.rules.discard_draft(row.path, expected_revision=receipt["revision"],
                                     expected_readiness_revision=receipt["readiness_revision"])
        elif action == "delete":
            self.rules.delete_never_active_ruleset(row.path)
        elif action == "deactivate":
            self.rules.deactivate_ruleset(row.assay_key)
        elif action == "trash":
            self.rules.delete_inventory_item(row.kind, row.path)
        return self.inventory()

    def handle(self, action, args, selection):
        try:
            return self._dispatch(action, args, selection)
        except (ValueError, AuthoringReadinessError, RuleSuiteError) as exc:
            raise RequestError(str(exc)) from exc

    def _dispatch(self, action, args, selection):
        rules = self.rules
        if action == "ruleList":
            return self.inventory()
        if action == "ruleMergePreview":
            result = rules.preview_consolidation()
            self.pending = (uuid4().hex, result["token"])
            return {"pairs": result["pairs"], "confirmation": self.pending[0]}
        if action == "ruleMergeConfirm":
            pending, self.pending = self.pending, None
            if not isinstance(pending, tuple) or len(pending) != 2 or pending[0] != args.get("confirmation"):
                raise RequestError("Bitte Vorschau neu laden.")
            return rules.consolidate_rules(pending[1])
        if action == "ruleIntegrity":
            return rules.validate_rules_integrity()
        if action == "ruleLibrary":
            from rule_editor.regex_library import REGEX_LIBRARY
            return REGEX_LIBRARY
        if action == "ruleDiscover":
            if not selection:
                return None
            text = rules.load_authoring_pdf_context(selection[0])["normalized_text"]
            result = {"file": Path(selection[0]).name, "candidates": [
                {"key": c.assay_key, "name": c.assay_name_hint or c.assay_name}
                for c in rules.discover_assay_candidates(text)]}
            self.discovery = selection[0]
            return result
        if action == "ruleCreate":
            key, name = args["key"].strip(), args["name"].strip()
            if any(k.strip("()").casefold() == key.strip("()").casefold()
                   for r in rules.list_inventory() if r.kind in ("active", "draft") for k in r.manufacturer_keys):
                raise RequestError("Kennung bereits vorhanden. Bitte bestehenden Eintrag öffnen.")
            if args.get("id"):
                source = self._selected(args["id"])
                if source.kind != "active":
                    raise RequestError("Bitte eine aktive Vorlage wählen.")
                item = rules.clone_ruleset_to_draft(source.assay_key, key, name,
                                                   include_fields=args.get("include", True))
            else:
                item = rules.create_draft_from_template_if_missing(key, name)
            if item["status"] != "created":
                raise RequestError("Entwurf existiert bereits.")
            return self.open(item["draft_path"], self.discovery if args.get("usePdf") else "")
        if action in ("ruleOpen", "rulePrepare", "ruleConfirm"):
            row = self._selected(args["id"])
            if action == "rulePrepare":
                return self._prepare(row, args["operation"])
            if action == "ruleConfirm":
                return self._confirm(row, args["confirmation"])
            if row.kind == "draft":
                return self.open(row.path)
            if row.kind == "active":
                item = rules.open_active_as_draft(row.assay_key)
            elif row.kind == "history":
                item = rules.open_history_as_draft(row.path)
            elif row.kind == "inactive":
                item = rules.open_inactive_as_draft(row.path)
            else:
                raise RequestError("Eintrag ist schreibgeschützt.")
            return self.open(item["draft_path"], message="Bestehender Entwurf geöffnet." if
                             item["status"] == "exists" else item.get("warning", ""))
        if not self.draft:
            raise RequestError("Bitte einen Entwurf öffnen.")
        result = self.draft.handle(action, args, selection)
        if action == "ruleActivate":
            self.draft = None
        return result
