from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from src.qualitycontrol.api import suggest_controls
from .extraction_controller import ExtractionController
from .results_controller import ResultsController
from .rules_controller import RuleSuiteController
from .settings_controller import SettingsController


@dataclass(frozen=True)
class DesktopAppServices:
    extraction: ExtractionController
    results: ResultsController
    rules: RuleSuiteController
    settings: SettingsController

    def test_candidate_template(self, job, candidate, template, *, confirmation=None):
        from src.jobqueue.api import get_job
        from src.ingestion.api import verified_pdf_source
        root = self.rules.project_root
        queued = get_job(root, job.job_id)
        if not queued or queued.status != job.queue_status or not queued.content_sha256:
            raise ValueError("Auftrag geändert.")
        with verified_pdf_source(root, job.pdf_path, queued.content_sha256, job_id=job.job_id) as (pdf, _):
            return self.rules.test_candidate_template(job, candidate, template, queued, pdf, confirmation=confirmation)

    def year_proposal(self, *, verify_files=False):
        from .year_import import YearProposal
        return YearProposal(self, verify_files=verify_files)

    def import_for_session(self, initials, *, active, paths=None):
        from .session_import import import_for_session
        return import_for_session(self, initials, active=active, paths=paths)

    def active_fields(self):
        choices = {}
        for entry in self.rules.list_inventory(kind="active"):
            if entry.valid:
                fields = self.rules.list_fields(entry.assay_key)
                choices[entry.assay_key] = {"name": entry.assay_name, "fields": list(fields),
                                            "keys": list(entry.manufacturer_keys),
                                            "suggestions": suggest_controls(fields)}
        return choices


def create_desktop_services(project_root: str | Path) -> DesktopAppServices:
    root = Path(project_root).resolve()
    settings = SettingsController(root)
    settings.load()
    provider = settings.load
    results = ResultsController(root, settings_provider=provider)
    extraction = ExtractionController(root, settings_provider=provider)
    return DesktopAppServices(
        extraction=extraction,
        results=results,
        rules=RuleSuiteController(root, settings_provider=provider, authoring_source_reader=results._authoring_sources,
                                  identity_job_retry=extraction.retry_identity_job,
                                  identity_source_location=extraction.identity_pdf_location,
                                  identity_jobs_reader=lambda: extraction.list_processing_items(create_missing=False)),
        settings=settings,
    )
