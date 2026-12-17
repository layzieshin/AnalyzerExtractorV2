"""One immutable archive preview per signed-in desktop session."""
from datetime import date
from pathlib import Path
from uuid import uuid4

from .review import RequestError


class Archive:
    def __init__(self, workspace):
        self.ws = workspace
        self.ticket = ""
        self.assignments = {}
        self.exceptions = set()
        self.hashes = {}

    def valid(self):
        return self.ws.active() and self.config == self.ws.s.settings.load()

    def _preview(self, cutoff):
        self.ticket = ""
        self.plan = self.ws.s.results.preview_monthly_archive(cutoff=date.fromisoformat(cutoff).isoformat(),
            store_path=self.ws.store, res_assignments=dict(self.assignments), without_res=tuple(self.exceptions),
            context_guard=self.valid)
        self.pdfs = {uuid4().hex:s for g in self.plan.groups for s in g.sources if s.kind == "pdf"}
        current = {s.path:s.sha256 for s in self.pdfs.values()}
        if not self.valid() or any(current.get(p) != h for p,h in self.hashes.items()):
            self.ticket = ""
            raise RequestError("Datei oder Einstellung geändert. Bitte Vorschau neu starten.")
        ids = {s.path:k for k,s in self.pdfs.items()}
        previous = self.choices
        self.choices = {g:previous.get(g,uuid4().hex) for g in self.plan.groups}
        self.ticket = uuid4().hex
        return dict(ticket=self.ticket, groups=[
            dict(id=g.group_id, plate=g.plate, date=g.measured_date, target=g.target_dir,
                 choice=self.choices[g], standalone=all(s.kind=="res" for s in g.sources),
                 skipped=[Path(p).name for p in getattr(g, "skipped_pdfs", ())],
                 eligible=g.eligible, reasons=g.reasons, files=[
                     dict(id=ids.get(s.path), file=Path(s.path).name, kind=s.kind,
                          exception=s.path in g.no_res_sources, assigned=s.path in self.assignments,
                          canOmit=self._missing(g,s), stored=s in g.related_res)
                     for s in (*g.sources,*g.related_res)]) for g in self.plan.groups])

    @staticmethod
    def _missing(group, source):
        return (source.kind == "pdf" and not group.related_res and source.path not in group.no_res_sources
                and not any(s.kind == "res" for s in group.sources)
                and f"RES fehlt: {Path(source.path).name}" in group.reasons)

    def handle(self, action, args, selection):
        if action == "archiveStart":
            self.config = self.ws.s.settings.load()
            self.ticket = uuid4().hex
            self.plan = None
            self.choices = {}
            self.hashes.clear()
            self.assignments.clear()
            self.exceptions.clear()
            return dict(ticket=self.ticket, cutoff=date.today().isoformat(),
                        folder=self.config.watch_input_path)
        if not self.ticket or args.get("ticket") != self.ticket or not self.valid():
            raise RequestError("Auswahl veraltet. Monatsarchiv bitte neu öffnen.")
        confirmed = args.get("confirm") is True
        if action == "archiveRecover" and confirmed:
            self.ticket = ""
            return len(self.ws.s.results.recover_monthly_archive(store_path=self.ws.store, context_guard=self.valid))
        if action == "archivePreview":
            self.cutoff = args["cutoff"]
            self.hashes.clear()
            self.assignments.clear()
            self.exceptions.clear()
            return self._preview(self.cutoff)
        if not self.plan or args.get("cutoff") != self.cutoff:
            raise RequestError("Bitte zuerst die Vorschau prüfen.")
        if action == "archiveCommit" and confirmed:
            selected = tuple(args["selected"])
            if not selected or not set(selected).issubset({g.group_id for g in self.plan.groups if g.eligible}):
                raise RequestError("Bitte nur vollständige Gruppen wählen.")
            self.ticket = ""
            return len(self.ws.s.results.commit_monthly_archive(self.plan,
                selected_group_ids=selected, res_assignments=dict(self.assignments),
                confirmed_skips=tuple(args.get("confirmedSkips", ())),
                without_res=tuple(self.exceptions), operator_initials=self.ws.initials, context_guard=self.valid))
        pdf = self.pdfs.get(args.get("pdf"))
        if pdf and action == "archiveAssign" and selection:
            self.assignments[pdf.path] = selection[0]
            self.exceptions.discard(pdf.path)
        elif pdf and action == "archiveExcept" and confirmed:
            if not any(pdf in g.sources and self._missing(g,pdf) for g in self.plan.groups):
                raise RequestError("Eine RES ist vorhanden oder die Zuordnung ist ungeklärt.")
            self.exceptions.add(pdf.path)
            self.assignments.pop(pdf.path, None)
        elif action == "archiveAssign" and not selection:
            return None
        else:
            raise RequestError("Archivaktion nicht bestätigt oder ungültig.")
        self.hashes[pdf.path] = pdf.sha256
        return self._preview(self.cutoff)
