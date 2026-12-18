"""Bind diagnostics actions to the displayed failure and its candidate set."""
from uuid import uuid4

from .review import RequestError


def _name(candidate):
    return candidate.assay_name_hint or candidate.assay_name or "Name fehlt"


class Diagnostics:
    def __init__(self, services):
        self.s = services
        self.jobs = {}
        self.candidates = {}
        self.templates, self.checked, self.editor = {}, None, None

    def handle(self, action, args):
        extraction, rules = self.s.extraction, self.s.rules
        if action == "diagnoses":
            self.config = self.s.settings.load()
            self.jobs = {uuid4().hex:j for j in extraction.list_job_diagnoses()}
            self.candidates.clear()
            self.checked = None
            return [dict(id=k, file=j.file_name, title=j.error_label, message=j.friendly_message)
                    for k,j in self.jobs.items()]
        job = self.jobs.get(args.get("id"))
        if not job or self.config != self.s.settings.load() or job not in extraction.list_job_diagnoses():
            raise RequestError("Diagnose veraltet. Bitte neu laden.")
        identity = any(src.job_id == job.job_id for case in rules.list_identity_case_items(
            store_path=self.config.sqlite_path) for src in case.sources)
        retry = not identity and job.retry_kind == "full_processing" and job.queue_status == "FAILED"
        if action == "diagnosis":
            self.candidates = {uuid4().hex:(job,c) for c in rules.discover_assay_candidates_for_job(job.job_id)
                               if not job.missing_sections or c.assay_key in job.missing_sections}
            self.templates = {uuid4().hex:t for t in rules.list_inventory() if t.kind=="active" and t.valid}
            self.checked = None
            return dict(templates=[dict(id=k,name=t.assay_name) for k,t in self.templates.items()],
                        text=job.technical_detail, context=job.context_text, truncated=job.context_truncated,
                        identity=identity, retry=retry, partial=bool(job.missing_sections), candidates=[
                            dict(id=k, name=_name(c), canCreate=bool(c.assay_key and c.known_status=="unknown"),
                                 known={"unknown":"Neue Kennung","known":"Bekannte Kennung"}.get(c.known_status,"Ungeprüft"),
                                 confidence={"high":"hoch","medium":"mittel","low":"gering"}.get(c.confidence,"offen"),
                                 source=c.line_text)
                            for k,(_,c) in self.candidates.items()])
        if action in ("diagnosisTest", "diagnosisCopy"):
            from src.rulesuite.api import RuleSuiteError
            pair = self.candidates.get(args.get("candidate"))
            template = self.templates.get(args.get("template"))
            if (identity or not (retry or job.queue_status=="DONE") or not pair or pair[0]!=job
                    or not pair[1].assay_key or pair[1].known_status!="unknown" or not template
                    or pair[1] not in rules.discover_assay_candidates_for_job(job.job_id)
                    or template not in rules.list_inventory()):
                raise RequestError("Nicht prüfbar: Quelle oder Vorlage geändert. Diagnose neu laden.")
            old, self.checked = self.checked, None
            copy = action=="diagnosisCopy"
            if copy and (not old or old[:3] != (pair, template, args.get("ticket")) or args.get("confirm") is not True):
                raise RequestError("Bitte Vorlage erneut testen.")
            try:
                result = self.s.test_candidate_template(job, pair[1], template, confirmation=old[3] if copy else None)
            except (OSError, RuntimeError, ValueError, RuleSuiteError) as exc:
                raise RequestError("Nicht prüfbar: " + str(exc)) from exc
            ticket = uuid4().hex
            if copy:
                if result["status"] != "created":
                    raise RequestError("Entwurf existiert bereits. Bitte in der RuleSuite öffnen.")
                self.editor = ticket, result["draft_path"], result["test_pdf"]
                return dict(editor=ticket)
            self.checked = pair, template, ticket, result.pop("token")
            result.pop("test_pdf")
            return dict(ticket=ticket, **result)
        if not retry or args.get("confirm") is not True:
            raise RequestError("Diese Diagnose ist schreibgeschützt oder nicht bestätigt.")
        if action == "diagnosisRetry":
            outcome = extraction.retry_diagnosis(job, self.config)
            self.jobs.clear()
            return dict(status=outcome.queue_status, message=outcome.message)
        pair = self.candidates.get(args.get("candidate"))
        if not pair or pair[0] != job or pair[1] not in rules.discover_assay_candidates_for_job(job.job_id):
            raise RequestError("Kandidat nicht mehr aktuell.")
        candidate = pair[1]
        if not candidate.assay_key or candidate.known_status != "unknown":
            raise RequestError("Neue Kennung nicht eindeutig belegt.")
        if any(r.kind == "active" and candidate.assay_key in r.manufacturer_keys for r in rules.list_inventory()):
            raise RequestError("Aktive Regel bitte direkt in der RuleSuite bearbeiten.")
        item = rules.create_draft_from_template_if_missing(candidate.assay_key,
            _name(candidate))
        self.candidates.clear()
        return item["status"]
