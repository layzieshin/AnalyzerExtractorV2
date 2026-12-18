"""Fresh, session-scoped imports. No scanning of the validation backlog."""
from __future__ import annotations

from pathlib import Path
from uuid import uuid4

from src.ingestion.api import verified_pdf_source
from src.jobcontroller.api import get_job_evidence, new_import_scope, verify_completed_job
from src.ruleresolver.api import verifies_rule_binding
from src.resultvalidation.api import validate_import


def _device(settings, inventory):
    device = settings.device_id or inventory.default_device_id
    matches = [d for d in inventory.devices if d.device_id == device]
    if (inventory.using_fallback or inventory.status != "ok" or len(matches) != 1
            or not matches[0].active or matches[0].incomplete):
        return None
    return device


def _automatic(services, record, settings, rule, initials, active, result):
    if not rule.enabled or not active():
        return
    root = services.extraction.project_root
    store = str(Path(settings.sqlite_path).resolve())
    device = _device(settings, services.settings.get_device_inventory())
    if not device:
        result["note"] = "Gerätezuordnung prüfen. Manuelle Validierung erforderlich."
        return
    current = services.extraction.get_import_record(record.ingestion_id)
    if (not current or current.processing_status != "DONE" or current.content_sha256 != record.content_sha256
            or current.processing_job_id != record.processing_job_id or current.archive_error):
        return
    receipt = verify_completed_job(root, record.processing_job_id, expected_sha256=record.content_sha256,
        expected_pdf_path=record.original_path, store_path=store, device_id=device, include_outputs=True)
    if not receipt["complete"]:
        return
    for run_id in receipt["inserted_run_ids"]:
        evidence = {"field": rule.field, "expected": rule.expected, "source": record.source_kind,
                    "job_id": record.processing_job_id, "device": device, "sha256": record.content_sha256,
                    "path": record.original_path}

        def check(state):
            frozen = state.get("source_provenance") or {}
            if "rule_binding" in frozen and not verifies_rule_binding(frozen, state["assay_key"]):
                return False
            # Recheck mutable inputs after BEGIN IMMEDIATE, before appending.
            if (not active() or services.settings.load() != settings or services.settings.automatic_rule() != rule
                    or _device(settings, services.settings.get_device_inventory()) != device):
                return False
            if any(not source.done and source.job_id == record.processing_job_id
                   for case in services.rules.list_identity_case_items(store_path=store) for source in case.sources):
                return False
            return active()

        try:
            with verified_pdf_source(root, record.original_path, record.content_sha256, job_id=record.processing_job_id):
                validate_import({"driver": "sqlite", "path": store}, run_id, initials,
                                request_id=uuid4().hex, project_root=str(root), rule=evidence, check_current=check)
            result["automatic"] += 1
        except Exception:
            # Import already succeeded. Never retry a validation behind the operator's back.
            result["note"] = "Nicht alle Messungen automatisch validiert. Bitte Ergebnisse prüfen."


def import_for_session(services, initials, *, active, paths, annual=None, resume=False):
    if not isinstance(initials, str) or not initials.strip() or not active():
        return []
    extraction = services.extraction
    settings = services.settings.load()
    rule = services.settings.automatic_rule()
    if annual and (settings != annual.settings or rule != annual.rule):
        raise ValueError("Importkontext geändert.")
    old = set() if annual else {j.job_id for j in extraction.list_processing_items(create_missing=False)}
    watching = paths is None
    params = {"year_source": annual.source} if annual else {}
    batch = extraction.run_watch_cycle() if watching else extraction.enqueue_manual_pdfs(paths, **params)
    results = []
    for item in batch.outcomes:
        result = {"file": item.file_name, "status": item.outcome, "automatic": 0, "note": ""}
        results.append(result)
        if item.outcome == "error":
            result["note"] = "Registrierung fehlgeschlagen. Quelle und vorhandenen Auftrag prüfen."
        if (item.outcome not in {"queued", "registered"} and not (resume and item.outcome == "skipped")) or not active():
            continue
        if not item.job_id or item.job_id in old:
            result["status"] = "skipped"
            continue
        old.add(item.job_id)
        try:
            record = extraction.get_import_record(item.ingestion_id)
            if (not record or record.processing_job_id != item.job_id
                    or record.source_kind != ("watch_folder" if watching else "manual")
                    or record.processing_status != "PENDING"):
                result["status"] = "skipped"
                continue
            prior = get_job_evidence(extraction.project_root, item.job_id, include_context=False)
            fresh = (not resume and prior is not None
                     and not prior.state_available and not prior.error)
            with new_import_scope(item.job_id if fresh and rule.enabled and (not annual or annual.automatic) else None):
                outcome = extraction.process_registered(record, settings)
                result["status"] = outcome.queue_status or "PENDING"
                if result["status"] == "FAILED":
                    from .presentation import friendly_processing_message
                    result["note"] = friendly_processing_message(outcome.message) or "Fehler – bitte Diagnose prüfen."
                if (fresh and outcome.processed and outcome.job_id == item.job_id
                        and outcome.submit_status == "DONE" and outcome.queue_status == "DONE"):
                    from src.qualitycontrol.api import skip_receipt
                    skip = skip_receipt({"driver": "sqlite", "path": settings.sqlite_path}, record.content_sha256)
                    if skip:
                        result["note"] = "Gemäß Regel nicht extrahiert: " + ", ".join(
                            item["assay_name"] for item in skip["sections"])
                        receipt = verify_completed_job(extraction.project_root, item.job_id,
                            expected_sha256=record.content_sha256, expected_pdf_path=record.original_path,
                            store_path=settings.sqlite_path, device_id=skip["device"])
                        if receipt.get("fully_skipped"):
                            result["status"] = "Vollständig übersprungen"
                            continue
                    if not annual or annual.automatic:
                        _automatic(services, record, settings, rule, initials, active, result)
        except Exception:
            result["note"] = "Verarbeitung prüfen. Keine automatische Wiederholung."
            if result["status"] in {"queued", "registered"}:
                result["status"] = "error"
    return results
