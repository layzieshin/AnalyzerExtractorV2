"""Session-bound QC selection. Calculations and immutable evidence stay in ResultsController."""
from pathlib import Path
from uuid import uuid4

from src.application.api import QualityControlApplicationError
from .review import RequestError


class Statistics:
    def __init__(self, results, initials):
        self.results = results
        self.initials = initials
        self.ticket = ""
        self.cases = {}

    def _list(self, selected=""):
        self.ticket = ""
        self.cases = {uuid4().hex: c for c in self.results.list_qc_lots()}
        return [dict(id=k, name=c.assay_name, identifier=c.assay_key, device=c.device_name, lot=c.kit_lot,
                     state=c.state, start=c.start_date, profiles=c.profile_options,
                     profile=c.profile_version_id, selected=c.lot_key == selected)
                for k, c in self.cases.items()]

    def _show(self, args):
        self.ticket = ""
        case = self.cases.get(args.get("id"))
        if not case:
            raise RequestError("Bitte die Chargenliste neu laden.")
        version = args.get("version") or None
        profile = args.get("profile") or case.profile_version_id
        if case.state == "closed" and profile != case.profile_version_id:
            raise RequestError("Abgeschlossene Charge: gespeichertes Profil verwenden.")
        versions = self.results.list_qc_report_versions(case)
        if version and version not in {v.version_id for v in versions}:
            raise RequestError("Berichtsfassung nicht gefunden.")
        self.detail = detail = self.results.get_qc_lot_detail(case, profile_version_id=profile)
        self.evidence = version or (case.version_id if case.state == "closed" else None)
        self.historical = bool(version)
        self.analysis = None
        note = ""
        try:
            self.analysis = self.results.get_qc_analysis(detail, evidence_lot_version_id=version)
        except QualityControlApplicationError as exc:
            if not self.evidence:
                raise
            note = str(exc)
        self.witnesses = {}
        if case.state == "open" and not version and profile == case.profile_version_id and detail.source_manifest["included"]:
            self.witnesses = {uuid4().hex: w for w in self.results.list_qc_close_witnesses(detail)}
        model = self.analysis.model if self.analysis else {}
        source = model.get("source_manifest", {})
        self.ticket = uuid4().hex
        defaults = {c["control_id"]: c["sd_reference"]["value"]
                    for c in detail.source_manifest["profile_snapshot"]["controls"]
                    if (c.get("sd_reference") or {}).get("kind") == "manual"}
        return dict(ticket=self.ticket, defaults=defaults if not self.evidence else {},
                    profile=next((v.profile_version_id for v in versions if v.version_id==self.evidence),profile),
                    versions=[dict(id=v.version_id, date=v.created_at_utc, profile=v.profile_version_id,
                    count=v.source_count, hash=v.pdf_sha256) for v in versions],
                    evidence=self.evidence, note=note, series=model.get("computed_series", []),
                    name=model.get("presentation", {}).get("assay_name") or case.assay_name,
                    included=source.get("included", []), excluded=source.get("excluded", []),
                    refs={k:v["kind"] for k,v in detail.sd_references.items()} if not self.evidence else {},
                    canReopen=not version and case.state == "closed" and bool(detail.source_manifest["included"]),
                    witnesses=[dict(id=k, lot=w.case.kit_lot, date=w.case.start_date)
                               for k,w in self.witnesses.items()])

    def handle(self, action, args, selection):
        if action == "qcList":
            return self._list()
        if action == "qcShow":
            return self._show(args)
        if not self.ticket or args.get("ticket") != self.ticket:
            raise RequestError("Auswahl veraltet. Bitte die Auswertung neu laden.")
        detail = self.detail
        if action == "qcExport" and self.evidence:
            if not selection:
                return None
            if Path(selection[0]).suffix.lower() != ".pdf":
                raise RequestError("Bitte einen PDF-Dateinamen wählen.")
            self.results.export_qc_report(detail.case, evidence_lot_version_id=self.evidence,
                destination=selection[0], include_explanations=args.get("explain") is True)
            return Path(selection[0]).name
        if args.get("confirm") is not True or self.historical or not detail.source_manifest["included"]:
            raise RequestError("Aktion nicht bestätigt oder keine aktuelle Auswertung.")
        audit = dict(operator_initials=self.initials, request_id=uuid4().hex)
        if action == "qcClose" and args.get("witness") in self.witnesses:
            self.results.close_qc_lot(detail, self.analysis, self.witnesses[args["witness"]], **audit)
        elif action == "qcReopen" and self.evidence and args.get("reason", "").strip():
            self.results.reopen_qc_lot(detail, reason=args["reason"].strip(), **audit)
        elif action == "qcSave" and not self.evidence:
            refs = {}
            for series in self.analysis.model["computed_series"]:
                key = series["control_id"]
                choice = args["choices"].get(key, {})
                mode = choice.get("mode", "keep")
                if mode == "manual":
                    refs[key] = {"kind": "manual", "value": choice["value"]}
                elif mode == "baseline":
                    refs[key] = {"kind": "confirmed_baseline", "confirmed": True}
                elif mode == "keep":
                    if key in detail.sd_references:
                        refs[key] = detail.sd_references[key]
                elif mode != "none":
                    raise RequestError("Ungültige SD-Referenz.")
            self.results.save_qc_lot(detail, refs, **audit)
        else:
            raise RequestError("Aktion nicht verfügbar. Bitte Auswahl prüfen.")
        return self._list(detail.case.lot_key)
