from __future__ import annotations

import json
import hashlib
import re
import tempfile
from collections import OrderedDict
from dataclasses import asdict, replace
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any
from weakref import WeakKeyDictionary

from src.dbwriter.api import (
    discard_duplicate_candidate as dbwriter_discard_duplicate_candidate,
    get_duplicate_candidate,
    list_duplicate_candidates,
    ResultRevisionError,
    select_result_revision,
)
from src.ingestion.api import (
    PathResolution, get_import_record, hash_stable_pdf, list_import_records, new_current_path_resolver,
    resolve_current_path,
)
from src.jobcontroller.api import device_status, get_job_evidence, reanalyze_run
from src.jobqueue.api import list_jobs
from src.qualitycontrol.api import (
    eligible_for_statistics, qc_population_index, MutationContext, QCAnalysis, QualityControlError, analyze_lot, close_lot, configure_lot, export_report_evidence,
    get_report_evidence, get_sd_reference_context, render_analysis_pdf, get_inventory as qc_get_inventory,
    get_lot_sources, get_lot, list_lots, list_profiles, lot_identity, open_lot, reopen_lot,
)
from src.resultstore.api import (
    compute_report_id,
    get_report_runs,
    get_result_run,
    get_result_store_status,
    list_report_summaries,
    list_result_assays,
    list_result_charges,
    list_result_runs,
)
from src.resultvalidation.api import (
    OperatorInitialsRequiredError,
    ResultValidationError,
    RunNotFoundError,
    RunValidation,
    UnsupportedValidationStoreError,
    ValidationAlreadyExistsError,
    ValidationAmbiguousError,
    ValidationMissingError,
    ValidationStoreBusyError,
    ValidationStoreMissingError,
    ValidationStoreUnreadableError,
    correct_validation,
    list_run_validations_readonly,
    ValidationStateConflictError,
    validate_run, acknowledge_failure,
)

from .desktop_actions import PathOpener, open_path
from .errors import PathOpenError, PdfPreviewError, QualityControlApplicationError, ReanalysisError, ReportNotFoundError, ValidationConflictError, ValidationInputError
from .models import (
    DesktopSettings,
    QCLotCase,
    QCLotDetail,
    QCAnalysisView,
    QCReportVersion,
    DuplicateCandidateDetail,
    DuplicateCandidateItem,
    DuplicateDecisionResult,
    DuplicateExistingRunItem,
    DuplicateFieldComparisonItem,
    ReportAssayGroup,
    ReportDetail,
    ReportFieldValue,
    ReportPdfPage,
    ReportRunOccurrence,
    ReportSummaryItem,
    RunValidationItem,
    ValidationQueueItem,
    ResultAssayItem,
    ResultChargeItem,
    ResultRunItem,
    ResultRunList,
    ResultStoreStatus,
    _ValidationIndex,
    ReanalysisBatchItem,
    ReanalysisBatchResult,
    ReanalysisComparison,
    ResultComparisonField,
)


from .presentation import map_ingestion_display_status
from .pdf_preview import render_pdf_page
from .rules_controller import RuleSuiteController


def _named_rows(rows: list[dict[str, Any]], project_root: Path) -> list[dict[str, Any]]:
    """Presentation only: immutable selected/original name, job evidence, catalog."""
    jobs: dict[str, Any] = {}
    catalog = None
    result = []
    for row in rows:
        key = str(row.get("assay_key") or "")
        selected = int(row.get("revision_id") or 0)
        if selected:
            revision = next((item for item in row.get("result_revisions", []) if item.get("revision_id") == selected), {})
            rules = revision.get("result", {}).get("ruleset", {})
        else:
            rules = row.get("source_provenance", {}).get("ruleset", {})
        name = str(rules.get("assay_name") or "").strip() if isinstance(rules, dict) else ""
        job_id = str(row.get("job_id") or (row.get("meta") or {}).get("job_id") or "")
        if not name and job_id:
            if job_id not in jobs:
                jobs[job_id] = get_job_evidence(project_root, job_id, include_context=False)
            evidence = jobs[job_id]
            steps = evidence.steps if evidence is not None and evidence.state_available else ()
            for field in ("writes", "assays"):
                names = []
                for step in steps:
                    items = step.get(field) if isinstance(step, dict) else None
                    if not isinstance(items, list):
                        continue
                    for item in items:
                        if not isinstance(item, dict) or item.get("assay_key") != key:
                            continue
                        candidate = item.get("assay_name")
                        if isinstance(candidate, str) and candidate.strip():
                            names.append(candidate.strip())
                if names:
                    name = " / ".join(dict.fromkeys(names))
                    break
        if not name:
            if catalog is None:
                try:
                    catalog = {key: item.assay_name.strip()
                               for item in RuleSuiteController(project_root).list_inventory(kind="active")
                               for key in getattr(item, "manufacturer_keys", (item.assay_key,))}
                except (OSError, ValueError, RuntimeError):
                    catalog = {}
            name = catalog.get(key, "")
        result.append({**row, "_assay_name": name or "Assayname fehlt"})
    return result


SettingsProvider = Callable[[], DesktopSettings]
_REVIEW_CACHE_BYTES = 36_000_000


def _empty_validation_index() -> _ValidationIndex:
    return _ValidationIndex({}, {}, frozenset())


def _new_list_path_context(project_root: Path):
    """Request-local import resolver and ordered queue snapshot."""
    resolve_path = new_current_path_resolver(project_root)
    queue_statuses: tuple[dict[str, str], dict[str, str]] | None = None

    def read_queue_statuses() -> tuple[dict[str, str], dict[str, str]]:
        nonlocal queue_statuses
        if queue_statuses is None:
            first, last = {}, {}
            for job in list_jobs(str(project_root), create_missing=False):
                first.setdefault(job.job_id, str(job.status or ""))
                last[str(job.job_id)] = str(job.status)
            queue_statuses = first, last
        return queue_statuses

    def display_queue_status(job_id: str) -> str:
        first, _last = read_queue_statuses()
        return first.get(job_id, "")

    def read_context(job_id: str, pdf_path: str) -> tuple[str, str, str, bool, str, str]:
        return _report_path_context(
            project_root, job_id=job_id, pdf_path=pdf_path,
            resolve_path=resolve_path, display_queue_status=display_queue_status,
        )

    return read_context, read_queue_statuses


class ResultsController:
    def __init__(
        self,
        project_root: str | Path,
        *,
        settings_provider: SettingsProvider,
        path_opener: PathOpener | None = None,
    ) -> None:
        self._project_root = Path(project_root).resolve()
        self._settings_provider = settings_provider
        self._path_opener = path_opener
        self._qc_previews: WeakKeyDictionary[object, dict] = WeakKeyDictionary()
        self._review_pages: WeakKeyDictionary[object, OrderedDict[tuple, ReportPdfPage]] = WeakKeyDictionary()

    @property
    def project_root(self) -> Path:
        return self._project_root

    def _store_spec(self) -> dict[str, str]:
        sqlite_path = self._settings_provider().sqlite_path
        return {"driver": "sqlite", "path": sqlite_path}

    def _capture_store(self, expected_path: str | None = None) -> dict[str, str]:
        spec = self._store_spec()
        spec["path"] = str(Path(spec["path"]).resolve())
        if expected_path and str(Path(expected_path).resolve()) != spec["path"]:
            raise ValidationConflictError("Der Ergebnisspeicher wurde geaendert. Bitte aktualisieren.")
        return spec

    def get_store_status(self) -> ResultStoreStatus:
        sqlite_path = self._settings_provider().sqlite_path
        raw = get_result_store_status(self._store_spec())
        return ResultStoreStatus(
            available=bool(raw.get("available")),
            driver=str(raw.get("driver") or "sqlite"),
            path=str(raw.get("path") or sqlite_path),
            message=str(raw.get("message") or ""),
            has_runs_table=bool(raw.get("has_runs_table")),
            columns=tuple(str(col) for col in (raw.get("columns") or [])),
            missing_core_columns=tuple(str(col) for col in (raw.get("missing_core_columns") or [])),
            schema_warnings=tuple(str(item) for item in (raw.get("schema_warnings") or [])),
        )

    def list_qc_lots(self) -> tuple[QCLotCase, ...]:
        spec = self._capture_store()
        try:
            inventory = qc_get_inventory(spec)
            devices = {row["device_id"]: row for row in inventory["snapshot"]["devices"]}
            profiles = list_profiles(spec)
            history = list_lots(spec, include_history=True)
            lots = {row["lot_key"]: row for row in history}
            closed = {row["lot_key"]: row for row in history if row["state"] == "closed"}
            families = self._qc_families()
            named = _named_rows([row for row in list_result_runs(spec, limit=None)["runs"]
                                 if eligible_for_statistics(row)], self._project_root)
            grouped = {}
            for row in named:
                grouped.setdefault((row.get("device_id"), row.get("assay_key"), row.get("lot_id")), []).append(row)
            identities = {(row.get("device_id"), row.get("assay_key"), row.get("lot_id"))
                          for row in named if row.get("lot_id") and row.get("device_id")}
            identities.update((row["device_id"], row["assay_key"], row["kit_lot"]) for row in lots.values())
            batch = qc_population_index(spec, named, inventory, list_profiles(spec, include_history=True)) if named else None
            cases = []
            for device_id, assay, kit_lot in sorted(identities):
                key = lot_identity(device_id, assay, kit_lot)
                lot = lots.get(key)
                group = grouped.get((device_id, assay, kit_lot), [])
                saved = closed.get(key, {})
                anchor = families.get(assay, (assay,))
                options = [(row["version_id"], row["snapshot"]["name"]) for row in profiles
                           if row["snapshot"]["device_id"] == device_id and row["snapshot"]["assay_key"] in anchor]
                selected = int(lot["snapshot"]["profile_version_id"]) if lot else (options[0][0] if len(options) == 1 else 0)
                if lot and selected not in {value[0] for value in options}:
                    options.insert(0, (selected, "Gespeichertes Prüfprofil"))
                device = devices.get(device_id, {})
                name = str(device.get("display_name") or f"{device_id} (unvollständig)")
                counts = batch.counts(group, selected, saved) if batch else (len(group), 0, 0)
                cases.append(QCLotCase(spec["path"], key, device_id, name, assay, kit_lot,
                    lot["state"] if lot else "unconfigured", int(lot["version_id"]) if lot else 0,
                    selected, tuple(options), str(lot["snapshot"].get("start_date") or "") if lot else "",
                    " / ".join(dict.fromkeys(row["_assay_name"] for row in group)) or "Assayname fehlt",
                    *counts, saved.get("created_at_utc", ""), saved.get("actor", ""), saved.get("version_id", 0)))
            return tuple(cases)
        except QualityControlError as exc:
            raise QualityControlApplicationError(str(exc)) from exc

    def _qc_families(self):
        try:
            active = RuleSuiteController(self._project_root).list_inventory(kind="active")
        except (OSError, ValueError, RuntimeError):
            # A missing catalog is never evidence of a shared test.
            return {}
        return {key: entry.manufacturer_keys for entry in active if getattr(entry, "valid", False)
                for key in entry.manufacturer_keys}

    def _qc_binding(self, case, spec, profile):
        if case.version_id:
            saved = get_lot(spec, case.lot_key)
            if saved["snapshot"]["profile_version_id"] == profile:
                return (case.assay_key, saved["snapshot"]["source_manifest"]["profile_snapshot"]["assay_key"])
        return self._qc_families().get(case.assay_key, (case.assay_key,))

    def _qc_case_store(self, case: QCLotCase) -> dict[str, str]:
        try:
            return self._capture_store(case.store_path)
        except ValidationConflictError as exc:
            raise QualityControlApplicationError("Der Ergebnisspeicher wurde gewechselt. Bitte die QC-Chargen neu laden.") from exc

    def get_qc_lot_detail(self, case: QCLotCase, *, profile_version_id: int | None = None) -> QCLotDetail:
        spec = self._qc_case_store(case)
        selected = profile_version_id or case.profile_version_id
        if selected not in {value[0] for value in case.profile_options}:
            raise QualityControlApplicationError("Bitte ein passendes Prüfprofil wählen.")
        try:
            manifest = get_lot_sources(spec, profile_version_id=selected, kit_lot=case.kit_lot,
                assay_key=case.assay_key, test_keys=self._qc_binding(case, spec, selected))
            if (manifest["device_id"], manifest["assay_key"]) != (case.device_id, case.assay_key):
                raise QualityControlApplicationError("Das Profil gehört zu einem anderen Gerät oder Assay.")
            lot = get_lot(spec, case.lot_key) if case.version_id else None
            if lot and lot["version_id"] != case.version_id:
                raise QualityControlApplicationError("Die Charge wurde geändert. Bitte neu laden.")
            return QCLotDetail(replace(case, profile_version_id=selected, start_date=manifest["start_date"] or ""),
                               manifest, lot["snapshot"]["sd_references"] if lot else {})
        except QualityControlError as exc:
            raise QualityControlApplicationError(str(exc)) from exc

    def save_qc_lot(self, detail: QCLotDetail, sd_references: dict[str, Any], *, operator_initials: str,
                    request_id: str) -> dict[str, Any]:
        case = detail.case
        spec = self._qc_case_store(case)
        try:
            context = MutationContext(operator_initials, request_id)
            if case.state == "unconfigured":
                return open_lot(spec, profile_version_id=case.profile_version_id, kit_lot=case.kit_lot,
                    assay_key=case.assay_key, test_keys=self._qc_binding(case, spec, case.profile_version_id),
                    expected_source_token=detail.source_manifest["source_token"], sd_references=sd_references, context=context)
            if case.state != "open":
                raise QualityControlApplicationError("Die Charge ist abgeschlossen. Bitte zuerst ausdrücklich wieder öffnen.")
            return configure_lot(spec, case.lot_key, expected_version_id=case.version_id,
                test_keys=self._qc_binding(case, spec, case.profile_version_id),
                profile_version_id=case.profile_version_id, expected_source_token=detail.source_manifest["source_token"],
                sd_references=sd_references, context=context)
        except QualityControlError as exc:
            raise QualityControlApplicationError(str(exc)) from exc

    def reopen_qc_lot(self, detail: QCLotDetail, *, operator_initials: str, request_id: str, reason: str) -> dict[str, Any]:
        spec = self._qc_case_store(detail.case)
        try:
            return reopen_lot(spec, detail.case.lot_key, expected_version_id=detail.case.version_id,
                expected_source_token=detail.source_manifest["source_token"], context=MutationContext(operator_initials, request_id, reason))
        except QualityControlError as exc:
            raise QualityControlApplicationError(str(exc)) from exc

    def _qc_current_lot(self, case: QCLotCase, spec: dict[str, str]) -> dict[str, Any] | None:
        current = next((row for row in list_lots(spec) if row["lot_key"] == case.lot_key), None)
        if (current["version_id"] if current else 0) != case.version_id:
            raise QualityControlApplicationError("Die Charge wurde geändert. Bitte neu laden.")
        return current

    def _qc_evidence(self, case: QCLotCase, version_id: int, spec: dict[str, str]) -> dict[str, Any]:
        version = next((row for row in list_lots(spec, include_history=True)
                        if row["lot_key"] == case.lot_key and row["version_id"] == version_id and row["state"] == "closed"), None)
        if version is None:
            raise QualityControlApplicationError("Der Nachweis gehört nicht zur ausgewählten Charge.")
        evidence = get_report_evidence(spec, lot_version_id=version_id)
        if evidence is None:
            raise QualityControlApplicationError("Der gespeicherte PDF-Nachweis fehlt.")
        return evidence

    def list_qc_report_versions(self, case: QCLotCase) -> tuple[QCReportVersion, ...]:
        spec = self._qc_case_store(case)
        try:
            result = []
            for row in list_lots(spec, include_history=True):
                if row["lot_key"] != case.lot_key or row["state"] != "closed":
                    continue
                evidence = self._qc_evidence(case, row["version_id"], spec)
                result.append(QCReportVersion(spec["path"], case.lot_key, row["version_id"], evidence["created_at_utc"],
                    row["snapshot"]["profile_version_id"], evidence["model_sha256"], evidence["pdf_sha256"],
                    int(evidence["model"]["source_manifest"]["population_count"])))
            return tuple(result)
        except QualityControlError as exc:
            raise QualityControlApplicationError(str(exc)) from exc

    def get_qc_analysis(self, detail: QCLotDetail, *, evidence_lot_version_id: int | None = None) -> QCAnalysisView:
        case = detail.case
        spec = self._qc_case_store(case)
        try:
            archived_id = evidence_lot_version_id if evidence_lot_version_id is not None else (case.version_id if case.state == "closed" else None)
            if archived_id is not None:
                evidence = self._qc_evidence(case, archived_id, spec)
                analysis = QCAnalysis.freeze(evidence["model"])
                if not analysis.is_supported:
                    raise QualityControlApplicationError("Diese gespeicherte Analysefassung kann nicht als Diagramm angezeigt werden; der originale PDF-Nachweis bleibt exportierbar.")
                return QCAnalysisView(case, analysis.model_json, analysis.model_sha256, archived_id, evidence["pdf_sha256"])
            current = self._qc_current_lot(case, spec)
            manifest = get_lot_sources(spec, profile_version_id=case.profile_version_id, kit_lot=case.kit_lot,
                assay_key=case.assay_key, test_keys=self._qc_binding(case, spec, case.profile_version_id))
            references = current["snapshot"]["sd_references"] if current else {}
            if manifest["source_token"] != detail.source_manifest["source_token"] or references != detail.sd_references:
                raise QualityControlApplicationError("Messwerte, Validierungen oder Referenzen wurden geändert. Bitte neu laden.")
            sd_context = get_sd_reference_context(spec, lot_key=case.lot_key, expected_version_id=case.version_id) if current else {}
            analysis = analyze_lot(manifest, references, sd_reference_context=sd_context)
            names = _named_rows([row for row in list_result_runs(spec, limit=None)["runs"]
                if row.get("id") in {item["run_id"] for item in manifest["population"]}], self._project_root)
            by_id = {row["id"]: row for row in names}
            if any(item["run_id"] not in by_id or
                   (int(by_id[item["run_id"]].get("revision_id") or 0), by_id[item["run_id"]].get("selection_token")) !=
                   (item["revision_id"], item["selection_token"]) for item in manifest["population"]):
                raise QualityControlApplicationError("Die Ergebnisnamen wurden geändert. Bitte neu laden.")
            model = analysis.to_dict()
            model["presentation"] = {"assay_name": " / ".join(dict.fromkeys(row["_assay_name"] for row in names)) or "Assayname fehlt",
                "run_assay_names": {str(row["id"]): row["_assay_name"] for row in names}}
            analysis = QCAnalysis.freeze(model)
            self._qc_current_lot(case, spec)
            return QCAnalysisView(case, analysis.model_json, analysis.model_sha256)
        except QualityControlError as exc:
            raise QualityControlApplicationError(str(exc)) from exc

    def list_qc_close_witnesses(self, detail: QCLotDetail) -> tuple[QCLotDetail, ...]:
        spec = self._qc_case_store(detail.case)
        result = []
        try:
            self._qc_current_lot(detail.case, spec)
            source = detail.source_manifest
            for case in self.list_qc_lots():
                if ((case.device_id, case.assay_key) != (detail.case.device_id, detail.case.assay_key)
                        or case.kit_lot == detail.case.kit_lot or case.store_path != spec["path"]):
                    continue
                manifest = get_lot_sources(spec, profile_version_id=detail.case.profile_version_id, kit_lot=case.kit_lot,
                    assay_key=case.assay_key, test_keys=self._qc_binding(detail.case, spec, detail.case.profile_version_id))
                if (manifest["included"] and source["included"] and manifest["start_date"] > source["start_date"]
                        and max(point["measured_at"] for point in manifest["included"]) > max(point["measured_at"] for point in source["included"])):
                    result.append(QCLotDetail(replace(case, profile_version_id=detail.case.profile_version_id,
                        start_date=manifest["start_date"]), manifest, {}))
            return tuple(result)
        except QualityControlError as exc:
            raise QualityControlApplicationError(str(exc)) from exc

    def _checked_qc_analysis(self, detail, displayed):
        expected = self.get_qc_analysis(detail)
        if (not displayed or expected.case != displayed.case or expected.model_sha256 != displayed.model_sha256
                or expected.model_json != displayed.model_json or expected.evidence_lot_version_id is not None):
            raise QualityControlApplicationError("Die angezeigte Auswertung ist veraltet. Bitte neu laden.")
        return QCAnalysis(expected.model_json, expected.model_sha256)

    def preview_qc_report(self, detail, displayed, *, scope, page_index=0, evidence_id=None,
                          print_copy=False, manufacturer=True, sd=True, explain=False):
        """One native selection, one original and at most one variant. No client PDF paths or bytes."""
        if (any(type(flag) is not bool for flag in (print_copy, manufacturer, sd, explain))
                or type(page_index) is not int or page_index < 0):
            raise QualityControlApplicationError("Bitte Seite und Druckoptionen prüfen.")
        case = detail.case
        try:
            spec = self._qc_case_store(case)
            if evidence_id is not None:
                saved = self._qc_evidence(case, evidence_id, spec)
                analysis = QCAnalysis.freeze(saved["model"])
                raw, digest = saved["pdf_bytes"], saved["pdf_sha256"]
            else:
                if case.state != "open" or not detail.source_manifest["included"]:
                    raise QualityControlApplicationError("Bitte zuerst die Charge einrichten und Werte prüfen.")
                analysis = self._checked_qc_analysis(detail, displayed)
            cache = self._qc_previews.setdefault(scope, {})
            identity = (case, evidence_id, analysis.model_sha256)
            if cache.get("identity") != identity:
                cache.clear()
                cache["identity"] = identity
            if evidence_id is None:
                if "original" not in cache:
                    cache["original"] = render_analysis_pdf(analysis)
                report = cache["original"]
                raw, digest = report.pdf_bytes, report.pdf_sha256
            if print_copy:
                options = (manufacturer, sd, explain)
                if cache.get("options") != options:
                    cache["copy"] = render_analysis_pdf(analysis, print_copy=True, show_manufacturer=manufacturer,
                                                         show_sd=sd, include_explanations=explain)
                    cache["options"] = options
                raw, digest = cache["copy"].pdf_bytes, cache["copy"].pdf_sha256
            if hashlib.sha256(raw).hexdigest() != digest:
                raise QualityControlApplicationError("PDF-Prüfsumme stimmt nicht. Bitte neu laden.")
            key = (digest, page_index)
            if cache.get("last") != key:
                with tempfile.TemporaryDirectory(prefix="arev2-qc-preview-") as directory:
                    snapshot = Path(directory) / "preview.pdf"
                    snapshot.write_bytes(raw)
                    cache["page"] = render_pdf_page(digest, str(snapshot), page_index=page_index, zoom=1.6)
                cache["last"] = key
            return cache["page"], digest
        except (QualityControlError, QualityControlApplicationError) as exc:
            self._qc_previews.pop(scope, None)
            raise QualityControlApplicationError(str(exc)) from exc
        except (PdfPreviewError, OSError) as exc:
            raise QualityControlApplicationError("Vorschauseite nicht verfügbar. Bitte erneut versuchen.") from exc

    def close_qc_lot(self, detail: QCLotDetail, analysis_view: QCAnalysisView, witness: QCLotDetail | None = None, *,
                     operator_initials: str, request_id: str, preview_scope=None) -> dict[str, Any]:
        case = detail.case
        spec = self._qc_case_store(case)
        if case.state != "open" or analysis_view.evidence_lot_version_id is not None or analysis_view.case != case:
            raise QualityControlApplicationError("Bitte eine aktuelle offene Auswertung wählen.")
        if detail.source_manifest["excluded"] or not detail.source_manifest["included"]:
            raise QualityControlApplicationError("Abschluss gesperrt: Bitte offene oder unvollständige Messungen klären.")
        try:
            current = self._qc_current_lot(case, spec)
            if current["snapshot"]["profile_version_id"] != case.profile_version_id:
                raise QualityControlApplicationError("Bitte das gewählte Prüfprofil zuerst für die Charge speichern.")
            if witness:
                self._qc_case_store(witness.case)
                if (witness.case.device_id, witness.case.assay_key, witness.case.profile_version_id) != (
                        case.device_id, case.assay_key, case.profile_version_id):
                    raise QualityControlApplicationError("Die Folgecharge gehört zu einem anderen Test oder Gerät.")
                self._qc_current_lot(witness.case, spec)
            analysis = self._checked_qc_analysis(detail, analysis_view)
            model = analysis.to_dict()
            cache = self._qc_previews.get(preview_scope) if preview_scope is not None else None
            if cache:
                report = cache.get("original")
                if (cache["identity"] != (case, None, analysis.model_sha256) or not report
                        or report.model_sha256 != analysis.model_sha256 or report.renderer_id != model["renderer_id"]
                        or hashlib.sha256(report.pdf_bytes).hexdigest() != report.pdf_sha256):
                    raise QualityControlApplicationError("Die Druckvorschau ist veraltet. Bitte neu laden.")
            else:
                report = render_analysis_pdf(analysis)
            self._qc_case_store(case)
            return close_lot(spec, case.lot_key, expected_version_id=case.version_id,
                expected_source_token=detail.source_manifest["source_token"], witness_kit_lot=witness.case.kit_lot if witness else "",
                expected_witness_source_token=witness.source_manifest["source_token"] if witness else "", analysis_model=model,
                pdf_bytes=report.pdf_bytes, pdf_sha256=report.pdf_sha256, algorithm_id=model["algorithm_id"],
                renderer_id=report.renderer_id, context=MutationContext(operator_initials, request_id))
        except QualityControlError as exc:
            raise QualityControlApplicationError(str(exc)) from exc

    def export_qc_report(self, case: QCLotCase, *, evidence_lot_version_id: int,
                         destination: str | Path, include_explanations: bool = False, print_copy: bool = False,
                         show_manufacturer: bool = True, show_sd: bool = True) -> dict[str, Any]:
        spec = self._qc_case_store(case)
        try:
            self._qc_evidence(case, evidence_lot_version_id, spec)
            return export_report_evidence(spec, lot_version_id=evidence_lot_version_id, destination=destination,
                include_explanations=include_explanations, print_copy=print_copy,
                show_manufacturer=show_manufacturer, show_sd=show_sd)
        except QualityControlError as exc:
            raise QualityControlApplicationError(str(exc)) from exc

    def list_assays(self) -> list[ResultAssayItem]:
        rows = list_result_assays(self._store_spec())
        names = _named_rows(list_result_runs(self._store_spec(), limit=None)["runs"], self._project_root)
        return [ResultAssayItem(assay_key=str(row.get("assay_key") or ""), assay_name=" / ".join(dict.fromkeys(
            item["_assay_name"] for item in names if item.get("assay_key") == row.get("assay_key"))) or "Assayname fehlt") for row in rows]

    def list_charges(self, assay_key: str) -> list[ResultChargeItem]:
        rows = list_result_charges(self._store_spec(), assay_key)
        return [
            ResultChargeItem(
                lot_id=str(row.get("lot_id") or ""),
                charge=str(row.get("charge") or row.get("lot_id") or ""),
            )
            for row in rows
        ]

    def list_runs(
        self,
        *,
        assay_key: str | None = None,
        charge: str | None = None,
        limit: int = 500,
    ) -> ResultRunList:
        raw = list_result_runs(
            self._store_spec(),
            assay_key=assay_key,
            charge=charge,
            limit=limit,
        )
        runs = tuple(_to_run_item(row, project_root=self._project_root) for row in _named_rows(list(raw.get("runs") or []), self._project_root))
        return ResultRunList(
            runs=runs,
            limit=int(raw.get("limit") or limit),
            truncated=bool(raw.get("truncated")),
            total_returned=int(raw.get("total_returned") or len(runs)),
        )

    def get_run_detail(self, run_id: int) -> ResultRunItem | None:
        raw = get_result_run(self._store_spec(), int(run_id))
        if raw is None:
            return None
        return _to_run_item(_named_rows([raw], self._project_root)[0], project_root=self._project_root)

    def list_recent_reports(self, *, limit: int | None = 50, store_path: str | None = None) -> list[ReportSummaryItem]:
        spec = self._capture_store(store_path)
        raw = list_report_summaries(spec, limit=limit, include_runs=True)
        prepared: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
        all_run_ids: list[int] = []
        for row in raw.get("reports") or []:
            runs = _named_rows(list(row.get("runs") or []), self._project_root)
            prepared.append((row, runs))
            all_run_ids.extend(_run_ids(runs))
        index = self._load_validation_index(all_run_ids, store_spec=spec) if prepared else _empty_validation_index()
        read_context, _read_queue_statuses = _new_list_path_context(self._project_root)
        return [
            _to_report_summary(
                row,
                project_root=self._project_root,
                runs=runs,
                validation_index=index,
                path_context=read_context(str(row.get("job_id") or ""), str(row.get("pdf_path") or "")),
            )
            for row, runs in prepared
        ]

    def get_report_detail(self, report_id: str, *, store_path: str | None = None) -> ReportDetail | None:
        target = str(report_id or "").strip()
        if not target:
            return None
        spec = self._capture_store(store_path)
        raw = get_report_runs(spec, target)
        if raw is None:
            return None
        runs = _named_rows(list(raw.get("runs") or []), self._project_root)
        raw["runs"] = runs
        raw["store_path"] = spec["path"]
        for row in runs:
            row["store_path"] = spec["path"]
        index = self._load_validation_index(_run_ids(runs), store_spec=spec)
        return _to_report_detail(
            raw,
            project_root=self._project_root,
            validation_index=index,
        )

    def list_skipped_imports(self, *, store_path):
        from src.qualitycontrol.api import skipped_imports
        from src.jobcontroller.api import verify_completed_job
        spec = self._capture_store(store_path)
        rows = []
        for saved in skipped_imports(spec):
            receipt = verify_completed_job(self._project_root, saved["digest"][:16],
                expected_sha256=saved["digest"], expected_pdf_path=saved["path"],
                store_path=spec["path"], device_id=saved["device"])
            rows.append(dict(file=Path(saved["path"]).name, device=saved["device"], date=saved["stamp"],
                status=("Vollständig übersprungen" if receipt.get("fully_skipped") else
                        "Teilweise übersprungen" if receipt.get("skipped") else "Import prüfen"),
                assays=[s["assay_name"] for s in saved["sections"]]))
        return rows

    def _monthly_reader(self, spec, context_guard=None):
        from .monthly_evidence import read_archive_evidence
        def read(paths):
            if context_guard is not None and not context_guard():
                raise ValueError("Auswahl oder Speichergeneration wurde geändert.")
            result = read_archive_evidence(self, self._capture_store(spec["path"]), paths, context_guard=context_guard)
            if context_guard is not None and not context_guard():
                raise ValueError("Auswahl oder Speichergeneration wurde geändert.")
            return result
        return read

    def preview_monthly_archive(self, *, cutoff: str, input_path: str | None = None, archive_path: str | None = None,
                                store_path: str | None = None, res_assignments=None, without_res=(), context_guard=None):
        from src.ingestion.api import preview_monthly_archive
        from .monthly_evidence import read_archive_evidence
        spec = self._capture_store(store_path)
        settings = self._settings_provider()
        return preview_monthly_archive(self._project_root,
            input_path=input_path if input_path is not None else settings.watch_input_path,
            archive_path=archive_path if archive_path is not None else (settings.watch_input_path if settings.archive_mode == "monthly" else settings.watch_backup_path),
            store_path=spec["path"], cutoff=cutoff, res_assignments=res_assignments, without_res=without_res,
            evidence_reader=self._monthly_reader(spec, context_guard))

    def commit_monthly_archive(self, preview, *, selected_group_ids=None, res_assignments=None, without_res=(), operator_initials="", context_guard=None, confirmed_skips=()):
        from src.ingestion.api import commit_monthly_archive
        from .monthly_evidence import read_archive_evidence
        spec = self._capture_store(preview.store_path)
        return commit_monthly_archive(self._project_root, preview, selected_group_ids=selected_group_ids, confirmed_skips=confirmed_skips,
            res_assignments=res_assignments, without_res=without_res, operator_initials=operator_initials,
            evidence_reader=self._monthly_reader(spec, context_guard))

    def recover_monthly_archive(self, *, store_path=None, context_guard=None):
        from src.ingestion.api import recover_monthly_archive
        from .monthly_evidence import read_archive_evidence
        spec = self._capture_store(store_path)
        return recover_monthly_archive(self._project_root, store_path=spec["path"],
            evidence_reader=self._monthly_reader(spec, context_guard))

    def find_report_pdf(self, report_id, search_path, *, store_path, context_guard=None):
        from src.ingestion.api import find_pdf_locations, register_pdf_location
        spec = self._capture_store(store_path)
        report = get_report_runs(spec, report_id)
        originals = {(row.get("original_result") or row).get("pdf_path", "") for row in (report or {}).get("runs", [])}
        hashes = {(row.get("original_result") or row).get("pdf_sha256", "") for row in (report or {}).get("runs", [])}
        if len(originals) != 1 or len(hashes) != 1 or len(next(iter(hashes), "")) != 64:
            raise PathOpenError("Vollständige eindeutige Originalidentität fehlt.")
        candidates = find_pdf_locations(search_path, next(iter(hashes)))
        if len(candidates) != 1:
            raise PathOpenError("Keine oder mehrere bytegleiche PDFs gefunden. Bitte eine konkrete Datei wählen.")
        self._capture_store(spec["path"])
        return register_pdf_location(self._project_root, next(iter(originals)), next(iter(hashes)), candidates[0], context_guard=context_guard)

    @staticmethod
    def _metadata_hash(value: object) -> str:
        return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()

    def _local_import_source(self, record: object, store_path: str) -> dict[str, Any] | None:
        resolved = resolve_current_path(self._project_root, record.processing_job_id, record.original_path)
        path = Path(resolved.current_pdf_path).resolve() if resolved.current_pdf_path else Path(record.current_path).resolve()
        relocated = path != Path(record.current_path).resolve()
        if not relocated and (record.archive_status not in {"NOT_REQUIRED", "PENDING"} or record.archived_at_utc):
            return None
        original = Path(record.original_path).resolve()
        if not relocated and path != original and record.archive_status != "NOT_REQUIRED":
            return None
        for raw in (record.watch_backup_path, record.archive_target, record.planned_archive_path):
            if not relocated and raw and (path == Path(raw).resolve() or path.is_relative_to(Path(raw).resolve())):
                return None
        if resolved.path_status != "resolved" or resolved.ingestion_id != record.ingestion_id or Path(resolved.current_pdf_path).resolve() != path:
            return None
        if not re.fullmatch(r"[0-9a-fA-F]{64}", record.content_sha256):
            return None
        try:
            digest, _size, _modified = hash_stable_pdf(path)
        except (OSError, RuntimeError):
            return None
        if digest != record.content_sha256.lower():
            return None
        return {"local": True, "kind": "current_import", "path": str(path), "sha256": digest,
                "original_path": str(original), "ingestion_id": record.ingestion_id,
                "job_id": record.processing_job_id, "store_path": store_path,
                "ledger_record_sha256": self._metadata_hash(asdict(record))}

    def _authoring_sources(self, *, matches_assay: Callable[[str], bool]) -> Iterator[dict[str, Any]]:
        """Read known current sources in the existing result/ingestion reader.

        Rules supplies the existing key predicate; this reader neither resolves
        assay names nor tests rules. No source discovery scans PDF directories.
        """
        settings = self._settings_provider()
        store_path = str(Path(settings.sqlite_path).resolve())
        records = list_import_records(self._project_root)
        records.sort(key=lambda item: (item.updated_at_utc, item.discovered_at_utc, item.ingestion_id), reverse=True)
        seen: set[str] = set()
        for record in records:
            source = self._local_import_source(record, store_path)
            if source is not None:
                seen.add(source["sha256"])
                yield source
        spec = {"driver": "sqlite", "path": store_path}
        status = get_result_store_status(spec)
        if not Path(store_path).exists():
            return
        if not status.get("available"):
            if status.get("message") == "Tabelle 'runs' nicht vorhanden.":
                return
            raise ValidationInputError("authoring_source_store_unreadable")
        if status.get("missing_core_columns") or not {"id", "assay_key", "lot_id", "pdf_path", "created_at"}.issubset(status.get("columns", ())):
            raise ValidationInputError("authoring_source_store_incompatible")
        rows = list_result_runs(spec, limit=None)["runs"]
        # Exact existing key predicate before any window, including older history.
        rows = [row for row in rows if matches_assay(str(row.get("assay_key") or ""))]
        visited_reports: set[str] = set()
        for row in rows:
            report_id = str(row.get("report_id") or "")
            if not report_id or report_id in visited_reports or row.get("revision_error"):
                continue
            visited_reports.add(report_id)
            detail = self.get_report_detail(report_id, store_path=store_path)
            if detail is None or not detail.path_available or detail.path_status == "ambiguous" or detail.archive_status not in {"", "NOT_REQUIRED", "PENDING"}:
                continue
            report = get_report_runs(spec, report_id)
            originals = {str(Path(item["original_result"]["pdf_path"]).resolve()) for item in report["runs"] if item.get("original_result", {}).get("pdf_path")} if report else set()
            if len(originals) != 1:
                continue
            path = Path(detail.current_pdf_path).resolve()
            source = None
            if detail.ingestion_id:
                record = get_import_record(self._project_root, detail.ingestion_id)
                source = self._local_import_source(record, store_path) if record is not None else None
            elif detail.path_status == "resolved" and path != Path(detail.pdf_path).resolve():
                from src.ingestion.api import verified_pdf_location
                expected = str(row.get("original_result", {}).get("pdf_sha256") or "")
                try:
                    verified = verified_pdf_location(self._project_root, detail.pdf_path, expected, job_id=detail.job_id)
                    if Path(verified).resolve() == path:
                        source = {"local": True, "path": str(path), "sha256": expected}
                except (OSError, RuntimeError, ValueError):
                    pass
            elif detail.path_status == "legacy_fallback" and path == Path(detail.pdf_path).resolve():
                # Unknown archival status is not positive evidence. The known
                # current workspace input area is the conservative legacy case.
                backup = str(getattr(settings, "watch_backup_path", "") or "")
                if not path.is_relative_to(self._project_root / "input") or (backup and path.is_relative_to(Path(backup).resolve())):
                    continue
                try:
                    digest, _size, _modified = hash_stable_pdf(path)
                except (OSError, RuntimeError):
                    continue
                if digest == str(row.get("original_result", {}).get("pdf_sha256") or "").lower():
                    source = {"local": True, "path": str(path), "sha256": digest}
            if source is None or source["sha256"] in seen:
                continue
            selected = next((item["result"] for item in row.get("result_revisions", []) if item["revision_id"] == row.get("revision_id")), row.get("source_provenance") or {})
            provenance = selected.get("source_provenance", selected)
            source_root = str(provenance.get("project_root") or "")
            if source_root and Path(source_root).resolve() != self._project_root:
                continue
            if source["sha256"] != str(row.get("original_result", {}).get("pdf_sha256") or "").lower():
                continue
            source.update(kind="result_history", original_path=next(iter(originals)), report_id=report_id, run_id=int(row["id"]), store_path=store_path, job_id=str(row.get("job_id") or ""),
                          selection_token=str(row.get("selection_token") or ""), revision_id=int(row.get("revision_id") or 0),
                          ruleset_file=str(row.get("ruleset_file") or ""), ruleset_sha256=str(selected.get("rule_sha256") or ""),
                          source_rule_sha256=str(provenance.get("rule_sha256") or ""), source_project_root=source_root,
                          source_provenance_sha256=self._metadata_hash(provenance))
            seen.add(source["sha256"])
            yield source

    def get_validation_case(self, report_id: str, run_id: int, *, store_path: str) -> ValidationQueueItem:
        """Read one exact report/run, including completed validation, in one store."""
        if not str(store_path or "").strip():
            raise ValidationInputError("Bitte einen Ergebnisspeicher angeben.")
        spec = self._capture_store(store_path)
        row = self._require_run_in_report(report_id, run_id, store_spec=spec)
        if row.get("payload_parse_error"):
            raise ValidationInputError("Die Ergebnisfelder konnten nicht gelesen werden.")
        row = _named_rows([row], self._project_root)[0]
        index = self._load_validation_index([int(run_id)], store_spec=spec)
        return self._validation_case(row, index, spec, report_id=str(report_id))

    def _validation_case(self, row: dict[str, Any], index: _ValidationIndex, spec: dict[str, str],
                         *, report_id: str = "", current_pdf_path: str | None = None) -> ValidationQueueItem:
        run_id = int(row["id"])
        record = index.latest_by_run_id.get(run_id)
        ambiguous = run_id in index.ambiguous_run_ids or (record is not None and not _validation_matches_row(record, row))
        if ambiguous:
            record = None
        job_id, pdf_path = str(row.get("job_id") or ""), str(row.get("pdf_path") or "")
        blocked = ""
        if current_pdf_path is None:
            context = _report_path_context(self._project_root, job_id=job_id, pdf_path=pdf_path)
            current_pdf_path, display_status = context[0], context[4]
            if _processing_needs_review(display_status) or display_status in {"Wartet", "Wird verarbeitet"}:
                blocked = f"Verarbeitung: {display_status}. Bitte zuerst die Verarbeitung klären."
            if job_id:
                evidence = get_job_evidence(self._project_root, job_id, include_context=False)
                if evidence is not None and evidence.state_available and evidence.status != "DONE":
                    blocked = f"Verarbeitung nicht abgeschlossen ({evidence.status}). Bitte zuerst die Verarbeitung klären."
        return ValidationQueueItem(
            report_id=report_id or str(row.get("report_id") or "") or compute_report_id(
                job_id, pdf_path=pdf_path, created_at=str(row.get("created_at") or ""), run_id=run_id),
            run_id=run_id, file_name=Path(pdf_path).name if pdf_path else "", current_pdf_path=current_pdf_path or pdf_path,
            assay_key=str(row.get("assay_key") or ""), lot_id=str(row.get("lot_id") or ""),
            device_id=str(row.get("device_id") or ""), created_at=str(row.get("created_at") or ""),
            fields=tuple(ReportFieldValue(str(key), _stringify_value(value))
                         for key, value in sorted(dict(row.get("payload") or {}).items(), key=lambda item: str(item[0]).casefold())),
            analyzer_status=device_status(row, self._project_root),
            failure_review=row.get("failure_review"),
            validation_ambiguous=bool(ambiguous), revision_id=int(row.get("revision_id") or 0),
            selection_token=str(row.get("selection_token") or ""), store_path=spec["path"], comparison=_comparison(row),
            reanalysis_history=_reanalysis_history(row), missing_fields=tuple(row.get("missing_fields") or ()),
            revision_error=str(row.get("revision_error") or ""), assay_name=str(row.get("_assay_name") or "Assayname fehlt"),
            current_validation=_to_validation_item(record) if record is not None else None,
            validation_history=tuple(_to_validation_item(item) for item in index.history_by_run_id.get(run_id, ())) if not ambiguous else (),
            activation_blocked_reason=blocked,
        )

    def list_open_validation_cases(self, *, limit: int | None = None, store_path: str | None = None) -> list[ValidationQueueItem]:
        """Return successful assay runs without an unambiguous effective validation."""
        requested_limit = None if limit is None else max(0, int(limit))
        if requested_limit == 0:
            return []
        spec = self._capture_store(store_path)
        path_contexts: dict[tuple[str, str], tuple[str, str, str, bool, str, str]] = {}
        read_context, read_queue_statuses = _new_list_path_context(self._project_root)
        _first, queue_status_by_job = read_queue_statuses()
        terminal_by_job: dict[str, bool] = {}
        open_items: list[ValidationQueueItem] = []
        page_size = 500
        raw = list_result_runs(spec, limit=None)
        all_runs = raw.get("runs") or []
        for offset in range(0, len(all_runs), page_size):
            runs = _named_rows(all_runs[offset:offset + page_size], self._project_root)
            index = self._load_validation_index(_run_ids(runs), store_spec=spec)
            for row in runs:
                run_id = row.get("id")
                if run_id is None or row.get("payload_parse_error"):
                    continue
                run_key = int(run_id)
                if row.get("failure_review") and not row.get("revision_error"):
                    continue
                ambiguous = run_key in index.ambiguous_run_ids
                record = index.latest_by_run_id.get(run_key)
                if record is not None:
                    if _validation_matches_row(record, row) and not ambiguous:
                        continue
                    ambiguous = True
                job_id = str(row.get("job_id") or "")
                if job_id:
                    queue_status = queue_status_by_job.get(job_id)
                    if queue_status is not None and queue_status != "DONE":
                        continue
                    terminal = terminal_by_job.get(job_id)
                    if terminal is None:
                        evidence = get_job_evidence(self._project_root, job_id, include_context=False)
                        terminal = not (
                            evidence is not None
                            and evidence.state_available
                            and evidence.status != "DONE"
                        )
                        terminal_by_job[job_id] = terminal
                    if not terminal:
                        continue
                pdf_path = str(row.get("pdf_path") or "")
                context_key = (job_id, pdf_path)
                path_context = path_contexts.get(context_key)
                if path_context is None:
                    path_context = read_context(job_id, pdf_path)
                    path_contexts[context_key] = path_context
                current_pdf_path, _ingestion_id, _path_status, _available, display_status, _archive = path_context
                if _processing_needs_review(display_status):
                    continue
                open_items.append(self._validation_case(row, index, spec, current_pdf_path=current_pdf_path))
        return open_items if requested_limit is None else open_items[:requested_limit]

    def validate_report_run(
        self,
        report_id: str,
        run_id: int,
        operator_initials: str,
        comment: str = "",
        *,
        expected_selection_token: str | None = None,
        store_path: str | None = None,
        request_id: str | None = None,
        require_verified_pdf: bool = False,
        failure_reason: str | None = None,
    ) -> RunValidationItem | None:
        from contextlib import ExitStack
        from src.ingestion.api import verified_pdf_source

        spec = self._capture_store(store_path)
        row = self._require_run_in_report(report_id, run_id, store_spec=spec)
        with ExitStack() as evidence:
            if require_verified_pdf or failure_reason is not None:
                detail = self.get_report_detail(report_id, store_path=spec["path"])
                if (not detail or detail.path_status in {"ambiguous", "unavailable"}
                        or len(detail.pdf_sha256 or "") != 64 or detail.pdf_sha256 != row.get("pdf_sha256")):
                    raise PdfPreviewError("Original-PDF ist nicht mehr eindeutig nachweisbar.")
                try:
                    evidence.enter_context(verified_pdf_source(self._project_root, detail.pdf_path,
                                                               detail.pdf_sha256, job_id=detail.job_id))
                except (OSError, RuntimeError, ValueError) as exc:
                    raise PdfPreviewError("Original-PDF fehlt oder wurde geändert.") from exc
            try:
                if failure_reason is not None:
                    return acknowledge_failure(spec, int(run_id), operator_initials, reason=failure_reason,
                        expected_selection_token=expected_selection_token, request_id=request_id,
                        project_root=str(self._project_root))
                record = validate_run(spec, int(run_id), operator_initials, comment,
                    expected_selection_token=expected_selection_token, request_id=request_id, project_root=str(self._project_root))
            except ResultValidationError as exc:
                raise _map_validation_error(exc) from exc
        return _to_validation_item(record)

    def correct_report_run(
        self,
        report_id: str,
        run_id: int,
        operator_initials: str,
        comment: str = "",
        *,
        expected_selection_token: str | None = None,
        store_path: str | None = None,
        request_id: str | None = None,
    ) -> RunValidationItem:
        spec = self._capture_store(store_path)
        self._require_run_in_report(report_id, run_id, store_spec=spec)
        try:
            record = correct_validation(spec, int(run_id), operator_initials, comment,
                expected_selection_token=expected_selection_token, request_id=request_id, project_root=str(self._project_root))
        except ResultValidationError as exc:
            raise _map_validation_error(exc) from exc
        return _to_validation_item(record)

    def reanalyze_selected_cases(self, cases: Sequence[ValidationQueueItem], operator_initials: str,
                                 *, request_id: str) -> ReanalysisBatchResult:
        """One captured store, sequential work, per-case results and no validation."""
        captured = tuple(cases)
        if not operator_initials.strip() or not request_id.strip():
            raise ReanalysisError("Bitte Initialen und Anfragekennung angeben.")
        spec = self._capture_store()
        items: list[ReanalysisBatchItem] = []
        seen: set[int] = set()
        for case in captured:
            if case.run_id in seen:
                continue
            seen.add(case.run_id)
            revision_id = None
            error = ""
            try:
                if case.store_path and str(Path(case.store_path).resolve()) != spec["path"]:
                    raise ReanalysisError("Der Ergebnisspeicher wurde geaendert. Bitte aktualisieren.")
                if case.validation_ambiguous or case.revision_error:
                    raise ReanalysisError("Die Ergebnishistorie ist ungeklaert. Bitte zuerst den Datenbestand klaeren.")
                self._require_run_in_report(case.report_id, case.run_id, store_spec=spec)
                result = reanalyze_run(self._project_root, spec, case.run_id,
                    expected_selection_token=case.selection_token, request_id=f"{request_id}:{case.run_id}",
                    operator_initials=operator_initials)
                revision_id = int(result["revision_id"])
                state = get_result_run(spec, case.run_id)
                revision = next(row for row in state["result_revisions"] if row["revision_id"] == revision_id)
                error = str(revision["result"].get("error") or "")
            except (ResultRevisionError, ResultValidationError, ReanalysisError, ValidationInputError, ReportNotFoundError) as exc:
                error = str(exc)
            items.append(ReanalysisBatchItem(case.report_id, case.run_id, revision_id, error))
        return ReanalysisBatchResult(tuple(items), spec["path"])

    def choose_reanalysis_result(self, case: ValidationQueueItem, action: str, operator_initials: str,
                                 *, request_id: str, note: str = "") -> None:
        spec = self._capture_store(case.store_path)
        self._require_run_in_report(case.report_id, case.run_id, store_spec=spec)
        if case.comparison is None:
            raise ReanalysisError("Kein aktueller Vergleich vorhanden. Bitte aktualisieren.")
        try:
            select_result_revision(spec["path"], case.run_id, case.comparison.revision_id,
                expected_selection_token=case.selection_token, action=action, request_id=request_id,
                decided_by=operator_initials, note=note)
        except (ResultRevisionError, ResultValidationError) as exc:
            raise ReanalysisError(str(exc)) from exc

    def open_report_pdf(self, report_id: str, *, store_path: str | None = None) -> str:
        detail = self.get_report_detail(report_id, store_path=store_path)
        if detail is None:
            raise ReportNotFoundError(f"report_not_found: {report_id}")
        if detail.path_status == "ambiguous":
            raise PathOpenError("report_pdf_ambiguous")
        if detail.path_status == "unavailable":
            raise PathOpenError("report_pdf_missing")
        if len(detail.pdf_sha256 or "") == 64:
            from src.ingestion.api import verified_pdf_source
            try:
                with verified_pdf_source(self._project_root, detail.pdf_path, detail.pdf_sha256, job_id=detail.job_id) as (current, _stream):
                    open_path(current, opener=self._path_opener)
                    return current
            except (OSError, RuntimeError, ValueError) as exc:
                raise PathOpenError("PDF fehlt oder entspricht nicht dem gespeicherten Original-SHA.") from exc
        pdf_path = str(detail.current_pdf_path or detail.pdf_path or "").strip()
        if not pdf_path:
            raise PathOpenError("report_pdf_missing")
        if not Path(pdf_path).is_file():
            raise PathOpenError(f"path_not_found: {pdf_path}")
        open_path(pdf_path, opener=self._path_opener)
        return pdf_path

    def render_report_pdf_page(self, report_id: str, *, page_index: int = 0, zoom: float = 1.0, store_path: str | None = None) -> ReportPdfPage:
        return self._render_report(report_id, page_index, zoom, store_path)

    def render_validation_page(
        self, case: ValidationQueueItem, page_index: int, *, evidence: bool = False, _preview_scope=None,
    ) -> ReportPdfPage:
        try:
            return self._render_validation_page(case, page_index, evidence, _preview_scope)
        except Exception:
            if _preview_scope is not None:
                self._review_pages.pop(_preview_scope, None)
            raise

    def _render_validation_page(self, case, page_index, evidence, preview_scope):
        spec = self._capture_store(case.store_path)
        row = self._require_run_in_report(case.report_id, case.run_id, store_spec=spec)
        if (row["selection_token"] != case.selection_token or row.get("revision_error")
                or (row.get("pending_revision") or {}).get("revision_id") !=
                (case.comparison.revision_id if case.comparison else None)):
            raise ValidationConflictError("Messung geändert. Bitte aktualisieren.")
        selected = next((rev["result"] for rev in row["result_revisions"]
                         if rev["revision_id"] == case.revision_id), row["source_provenance"])
        proof = {"snapshot": selected, "payload": row["payload"], "assay_key": row["assay_key"],
                 "block_hash": row.get("assay_block_hash"), "pdf_sha256": row.get("pdf_sha256")}
        preview = {}
        if preview_scope is not None:
            preview = {
                "preview_pages": self._review_pages.setdefault(preview_scope, OrderedDict()),
                "preview_identity": (spec["path"], case.run_id, case.revision_id, case.selection_token,
                                     case.comparison.revision_id if case.comparison else None,
                                     case.activation_blocked_reason, case.validation_ambiguous,
                                     row.get("pdf_path"), case.current_pdf_path),
                "refresh_preview": evidence,
            }
        return self._render_report(case.report_id, page_index, 2.0, case.store_path,
                                   expected_hash=proof["pdf_sha256"] or "", proof=proof if evidence else None,
                                   **preview)

    def _render_report(self, report_id, page_index, zoom, store_path, *, expected_hash=None, proof=None,
                       preview_pages=None, preview_identity=None, refresh_preview=False):
        """Resolve a report through ingestion, then render it in an isolated process."""
        detail = self.get_report_detail(report_id, store_path=store_path)
        if detail is None:
            raise PdfPreviewError("Der Bericht ist nicht mehr verfuegbar. Bitte aktualisieren.")
        if detail.path_status == "ambiguous":
            raise PdfPreviewError("Die PDF-Quelle ist nicht eindeutig. Bitte den Import klaeren.")
        if detail.path_status == "unavailable":
            raise PdfPreviewError("Der verifizierte PDF-Ort ist nicht mehr verfügbar. Bitte PDF wiederfinden.")
        if expected_hash is not None and (len(expected_hash) != 64 or detail.pdf_sha256 != expected_hash):
            raise PdfPreviewError("Der Originalnachweis für diese Messung fehlt.")
        if len(detail.pdf_sha256 or "") == 64:
            from src.ingestion.api import verified_pdf_source
            from .pdf_preview import MAX_PAGES, MAX_PDF_BYTES
            if preview_pages is not None and (type(page_index) is not int or not 0 <= page_index < MAX_PAGES):
                raise PdfPreviewError("Die angeforderte PDF-Seite ist ungueltig.")
            key = None
            try:
                with verified_pdf_source(self._project_root, detail.pdf_path, detail.pdf_sha256, job_id=detail.job_id) as (current, stream):
                    payload = stream.read(MAX_PDF_BYTES + 1)
                    if len(payload) > MAX_PDF_BYTES:
                        raise ValueError("PDF überschreitet 128 MB.")
                    if preview_pages is not None:
                        identity = (preview_identity, detail.report_id, detail.job_id, detail.pdf_path,
                                    detail.current_pdf_path, current, detail.pdf_sha256, detail.path_status,
                                    detail.display_status, detail.archive_status, detail.validation_status,
                                    detail.report_status, zoom)
                        if preview_pages and next(iter(preview_pages))[0] != identity:
                            preview_pages.clear()
                        key = (identity, page_index)
                        if not refresh_preview and key in preview_pages:
                            preview_pages.move_to_end(key)
                            return preview_pages[key]
                with tempfile.TemporaryDirectory(prefix="arev2-report-snapshot-") as temporary:
                    snapshot = Path(temporary) / "source.pdf"
                    snapshot.write_bytes(payload)
                    page = render_pdf_page(detail.report_id, str(snapshot), page_index=page_index, zoom=zoom,
                                           **({"proof": proof} if proof else {}))
                if key is not None:
                    preview_pages.pop(key, None)
                    page_size = len(page.image_data)
                    if page_size <= _REVIEW_CACHE_BYTES:
                        while (len(preview_pages) >= 2 or
                               page_size + sum(len(p.image_data) for p in preview_pages.values()) > _REVIEW_CACHE_BYTES):
                            preview_pages.popitem(last=False)
                        preview_pages[key] = replace(page, review=None)
                return page
            except (OSError, RuntimeError, ValueError) as exc:
                raise PdfPreviewError("PDF fehlt oder entspricht nicht dem gespeicherten Original-SHA.") from exc
        path = str(detail.current_pdf_path or detail.pdf_path or "").strip()
        if not path or not Path(path).is_file():
            raise PdfPreviewError("Die PDF-Quelle wurde nicht gefunden. Bitte den Import pruefen.")
        return render_pdf_page(detail.report_id, path, page_index=page_index, zoom=zoom)

    def list_duplicate_candidates(self, *, status: str = "pending", store_path: str | None = None) -> list[DuplicateCandidateItem]:
        spec = self._capture_store(store_path)
        rows = list_duplicate_candidates(spec["path"], status=status)
        return [_to_duplicate_candidate_item(row) for row in _named_rows(rows, self._project_root)]

    def get_duplicate_candidate_detail(self, candidate_id: int, *, store_path: str | None = None) -> DuplicateCandidateDetail | None:
        spec = self._capture_store(store_path)
        raw = get_duplicate_candidate(spec["path"], int(candidate_id))
        if raw is None:
            return None
        candidate = raw.get("candidate")
        if not isinstance(candidate, dict):
            return None
        existing = raw.get("existing") if isinstance(raw.get("existing"), dict) else {}
        comparison = raw.get("field_comparison")
        if existing.get("run_id"):
            selected = get_result_run(spec, int(existing["run_id"]))
            if selected:
                existing = {
                    **existing,
                    **{key: selected[key] for key in ("lot_id", "dedupe_key", "dedupe_version", "dedupe_basis", "payload")},
                    "_assay_name": _named_rows([selected], self._project_root)[0]["_assay_name"],
                }
                existing_payload, candidate_payload = existing["payload"], candidate.get("payload")
                if isinstance(existing_payload, dict) and isinstance(candidate_payload, dict):
                    comparison = [
                        {"field": key, "existing": existing_payload.get(key), "candidate": candidate_payload.get(key),
                         "same": existing_payload.get(key) == candidate_payload.get(key)}
                        for key in sorted(set(existing_payload) | set(candidate_payload), key=str)
                    ]
        return DuplicateCandidateDetail(
            candidate=_to_duplicate_candidate_item(_named_rows([candidate], self._project_root)[0]),
            existing=_to_duplicate_existing_run(existing),
            field_comparison=_to_field_comparison(comparison),
        )

    def discard_duplicate_candidate(
        self,
        candidate_id: int,
        *,
        decided_by: str = "desktop-app",
        note: str = "",
        store_path: str | None = None,
    ) -> DuplicateDecisionResult:
        spec = self._capture_store(store_path)
        raw = dbwriter_discard_duplicate_candidate(
            spec["path"],
            int(candidate_id),
            decided_by=decided_by,
            note=note,
        )
        return DuplicateDecisionResult(
            candidate_id=int(raw.get("candidate_id") or candidate_id),
            status=str(raw.get("status") or ""),
            action=str(raw.get("action") or ""),
            decision_at=str(raw.get("decision_at") or ""),
            decision_by=str(raw.get("decision_by") or ""),
            decision_note=str(raw.get("decision_note") or ""),
        )

    def _load_validation_index(self, run_ids: list[int], *, store_spec: dict[str, str] | None = None) -> _ValidationIndex:
        spec = store_spec if store_spec is not None else self._capture_store()
        pending: list[int] = []
        seen: set[int] = set()
        for run_id in run_ids:
            if run_id in seen:
                continue
            seen.add(run_id)
            pending.append(run_id)
        ambiguous: set[int] = set()
        listed = None
        while pending:
            try:
                listed = list_run_validations_readonly(spec, pending)
                break
            except ValidationAmbiguousError as exc:
                bad_id = exc.run_id
                if not isinstance(bad_id, int) or isinstance(bad_id, bool) or bad_id not in pending:
                    raise _map_validation_error(exc) from exc
                ambiguous.add(bad_id)
                pending = [item for item in pending if item != bad_id]
            except ResultValidationError as exc:
                raise _map_validation_error(exc) from exc
        history: dict[int, tuple[RunValidation, ...]] = {}
        latest: dict[int, RunValidation] = {}
        if listed is not None:
            grouped: dict[int, list[RunValidation]] = {}
            for record in listed.records:
                grouped.setdefault(record.run_id, []).append(record)
            history = {run_id: tuple(items) for run_id, items in grouped.items()}
            latest = {int(run_id): record for run_id, record in listed.latest_by_run_id.items()}
        return _ValidationIndex(latest, history, frozenset(ambiguous))

    def _require_run_in_report(self, report_id: str, run_id: int, *, store_spec: dict[str, str] | None = None) -> dict[str, Any]:
        target = str(report_id or "").strip()
        spec = store_spec if store_spec is not None else self._capture_store()
        raw = get_report_runs(spec, target) if target else None
        if raw is None:
            raise ReportNotFoundError(f"report_not_found: {report_id}")
        for row in raw.get("runs") or []:
            if row.get("id") is not None and int(row["id"]) == int(run_id):
                return row
        raise ValidationInputError("run_not_in_report")


def _run_ids(runs: list[dict[str, Any]]) -> list[int]:
    ids: list[int] = []
    for row in runs:
        run_id = row.get("id")
        if run_id is None:
            continue
        ids.append(int(run_id))
    return ids


def _processing_needs_review(display_status: str) -> bool:
    text = str(display_status or "").casefold()
    if "fehlgeschlagen" in text:
        return True
    return any(token in text for token in ("klaerung", "klärung", "klaerfall", "klärfall"))


def _coverage_status(validated: int, total: int) -> str:
    if total <= 0 or validated <= 0:
        return "Unvalidiert"
    if validated >= total:
        return "Validiert"
    return "Teilweise validiert"


def _validation_view(
    runs: list[dict[str, Any]],
    index: _ValidationIndex,
    processing_status: str,
) -> tuple[str, str]:
    validated = 0
    review_required = False
    for row in runs:
        if row.get("payload_parse_error") or row.get("revision_error") or row.get("pending_revision") or (row.get("missing_fields") and not row.get("failure_review")):
            review_required = True
        run_id = row.get("id")
        if run_id is None:
            continue
        run_key = int(run_id)
        if run_key in index.ambiguous_run_ids:
            review_required = True
            continue
        record = index.latest_by_run_id.get(run_key)
        if record is not None:
            if _validation_matches_row(record, row):
                validated += 1
            else:
                review_required = True
    seen = sum(bool(row.get("failure_review")) for row in runs)
    coverage = _coverage_status(validated, len(runs))
    if seen:
        coverage = ("Gesehen – Analysenlauf fehlgeschlagen" if seen == len(runs)
                    else f"{validated} validiert · {seen} Fehlversuch(e) gesehen · {len(runs)-seen-validated} offen")
    if review_required or _processing_needs_review(processing_status):
        return coverage, "Prüfung erforderlich"
    return coverage, coverage


def _validation_matches_row(record: RunValidation, row: dict[str, Any]) -> bool:
    return record.revision_id == int(row.get("revision_id") or 0) and record.selection_id == row.get("selection_id")


def _comparison(row: dict[str, Any]) -> ReanalysisComparison | None:
    if row.get("revision_error"):
        return None
    pending = row.get("pending_revision")
    if not pending:
        return None
    candidate = pending["result"]
    old = dict(row.get("source_provenance") or {})
    selected_revision = next((item for item in row["result_revisions"] if item["revision_id"] == row["revision_id"]), None)
    if selected_revision is not None:
        old = dict(selected_revision["result"])
    old.update({key: row.get(key) for key in ("payload", "lot_id", "device_id", "dedupe_key", "dedupe_basis", "dedupe_version", "ruleset_file")})
    old["revision_id"] = int(row.get("revision_id") or 0)
    old["selection_id"] = row.get("selection_id")
    new = dict(candidate)
    new.update({key: pending[key] for key in ("revision_id", "request_id", "created_by", "created_at", "supersedes_revision_id")})
    old_payload = row["payload"]
    new_payload = candidate.get("payload") or {}
    fields = tuple(ResultComparisonField(str(key), _stringify_value(old_payload.get(key)),
        _stringify_value(new_payload.get(key)), old_payload.get(key) != new_payload.get(key))
        for key in sorted(set(old_payload) | set(new_payload), key=str.casefold))
    metadata = tuple(ResultComparisonField(str(key), _metadata_value(old.get(key)),
        _metadata_value(new.get(key)), old.get(key) != new.get(key))
        for key in sorted((set(old) | set(new)) - {"payload"}, key=str.casefold))
    configured = [str(field["key"]) for field in candidate.get("ruleset", {}).get("extract_rules", {}).get("fields", []) if field.get("key")]
    def complete(payload):
        return bool(configured) and all(payload.get(key) is not None and str(payload[key]).strip() for key in configured)
    verified = bool(candidate.get("source_verified") and candidate.get("ruleset") and candidate.get("rule_sha256"))
    old_complete = complete(old_payload)
    new_complete = complete(new_payload)
    error = str(candidate.get("error") or "")
    if not old_complete:
        missing = [key for key in configured if old_payload.get(key) is None or not str(old_payload[key]).strip()]
        error = (error + "\n" if error else "") + "Alte Werte erfuellen den aktuellen Feldvertrag nicht: " + ", ".join(missing)
    return ReanalysisComparison(int(pending["revision_id"]), fields, metadata, verified,
        verified and old_complete and not row.get("revision_error"),
        verified and new_complete and not candidate.get("error") and not row.get("revision_error"), error)


def _metadata_value(value: object) -> str:
    return "" if value is None else json.dumps(value, ensure_ascii=False, sort_keys=True)


def _reanalysis_history(row: dict[str, Any]) -> tuple[ReportFieldValue, ...]:
    if row.get("revision_error"):
        return (ReportFieldValue("Nacharbeit", str(row["revision_error"])),)
    history = []
    for revision in row.get("result_revisions") or []:
        detail = f"{revision['created_at']} | {revision['created_by']} | Anfrage {revision['request_id']}"
        error = revision["result"].get("error")
        history.append(ReportFieldValue(f"Analyse {revision['revision_id']}", detail + (f" | Nacharbeit: {error}" if error else " | vollstaendig")))
    for selection in row.get("result_selections") or []:
        action = "Neue Werte uebernommen" if selection["action"] == "accept_new" else "Alte Werte behalten"
        history.append(ReportFieldValue(f"Auswahl {selection['selection_id']}",
            f"{selection['created_at']} | {selection['decided_by']} | {action} | Revision {selection['revision_id']} | {selection['note']}"))
    return tuple(history)


def _map_validation_error(exc: ResultValidationError) -> ValidationConflictError | ValidationInputError:
    if isinstance(exc, ValidationStateConflictError):
        return ValidationConflictError(str(exc))
    if isinstance(exc, ValidationAlreadyExistsError):
        return ValidationConflictError("validation_already_exists")
    if isinstance(exc, ValidationMissingError):
        return ValidationConflictError("validation_missing")
    if isinstance(exc, ValidationAmbiguousError):
        return ValidationConflictError("validation_ambiguous")
    if isinstance(exc, OperatorInitialsRequiredError):
        return ValidationInputError("operator_initials_required")
    if isinstance(exc, RunNotFoundError):
        return ValidationInputError("run_not_found")
    if isinstance(exc, ValidationStoreMissingError):
        return ValidationInputError("validation_store_missing")
    if isinstance(exc, ValidationStoreBusyError):
        return ValidationInputError("validation_store_busy")
    if isinstance(exc, (ValidationStoreUnreadableError, UnsupportedValidationStoreError)):
        detail = str(exc).strip()
        generic = {
            "Datenbank konnte nicht gelesen werden.",
            "Der Ergebnisspeicher wird nicht unterstützt.",
        }
        if detail and detail not in generic:
            return ValidationInputError(f"validation_store_unreadable: {detail}")
        return ValidationInputError("validation_store_unreadable")
    if str(exc).strip() == "Kommentar muss Text sein.":
        return ValidationInputError("validation_comment_invalid")
    return ValidationInputError("validation_store_unreadable")


def _to_validation_item(record: RunValidation) -> RunValidationItem:
    return RunValidationItem(
        validation_id=record.validation_id,
        run_id=record.run_id,
        operator_initials=record.operator_initials,
        validated_at_utc=record.validated_at_utc,
        comment=record.comment,
        supersedes_validation_id=record.supersedes_validation_id,
        created_at_utc=record.created_at_utc,
        revision_id=record.revision_id,
        selection_id=record.selection_id,
        selection_token=record.selection_token,
        automatic_rule=json.loads(record.automatic_rule) if getattr(record, "automatic_rule", "") else None,
    )


def _report_path_context(
    project_root: Path,
    *,
    job_id: str,
    pdf_path: str,
    resolve_path: Callable[[str, str], PathResolution] | None = None,
    display_queue_status: Callable[[str], str] | None = None,
) -> tuple[str, str, str, bool, str, str]:
    path_info = resolve_path(job_id, pdf_path) if resolve_path is not None else resolve_current_path(project_root, job_id, pdf_path)
    queue_status = ""
    if job_id:
        if display_queue_status is not None:
            queue_status = display_queue_status(job_id)
        else:
            for job in list_jobs(str(project_root), create_missing=False):
                if job.job_id == job_id:
                    queue_status = str(job.status or "")
                    break

    ledger_processing = ""
    archive_status = ""
    if path_info.path_status == "resolved" and path_info.ingestion_id:
        record = get_import_record(project_root, path_info.ingestion_id)
        if record is not None:
            ledger_processing = str(record.processing_status or "")
            archive_status = str(record.archive_status or "")
    elif (
        path_info.path_status == "legacy_fallback"
        and not job_id
        and not queue_status
        and not path_info.ingestion_id
    ):
        ledger_processing = "DONE"

    display_status = map_ingestion_display_status(
        ledger_processing,
        archive_status,
        queue_status=queue_status,
    )
    current_path = path_info.current_pdf_path
    path_available = bool(current_path and Path(current_path).is_file())
    return (
        path_info.current_pdf_path,
        path_info.ingestion_id,
        path_info.path_status,
        path_available,
        display_status,
        archive_status,
    )


def _to_report_summary(
    row: dict[str, Any],
    *,
    project_root: Path,
    runs: list[dict[str, Any]] | None = None,
    validation_index: _ValidationIndex | None = None,
    path_context: tuple[str, str, str, bool, str, str] | None = None,
) -> ReportSummaryItem:
    job_id = str(row.get("job_id") or "")
    pdf_path = str(row.get("pdf_path") or "")
    report_id = str(row.get("report_id") or compute_report_id(job_id, pdf_path=pdf_path))
    current_pdf_path, ingestion_id, path_status, path_available, display_status, archive_status = path_context or _report_path_context(
        project_root,
        job_id=job_id,
        pdf_path=pdf_path,
    )
    assay_keys = tuple(str(key) for key in (row.get("assay_keys") or []))
    device_ids = tuple(str(device) for device in (row.get("device_ids") or []))
    report_runs = list(runs if runs is not None else [])
    index = validation_index if validation_index is not None else _empty_validation_index()
    validation_status, report_status = _validation_view(report_runs, index, display_status)
    return ReportSummaryItem(
        report_id=report_id,
        job_id=job_id,
        pdf_path=pdf_path,
        file_name=Path(pdf_path).name if pdf_path else "",
        current_pdf_path=current_pdf_path,
        run_count=int(row.get("run_count") or 0),
        assay_count=int(row.get("assay_count") or 0),
        latest_created_at=str(row.get("latest_created_at") or ""),
        path_status=path_status,
        pdf_sha256=str(row.get("pdf_sha256") or ""),
        ingestion_id=ingestion_id,
        earliest_created_at=str(row.get("earliest_created_at") or ""),
        device_ids=device_ids,
        assay_keys=assay_keys,
        display_status=display_status,
        archive_status=archive_status,
        path_available=path_available,
        validation_status=validation_status,
        report_status=report_status,
        assay_names=tuple(dict.fromkeys(str(item.get("_assay_name") or "Assayname fehlt") for item in report_runs)),
        lot_ids=tuple(dict.fromkeys(str(item.get("lot_id") or "") for item in report_runs if item.get("lot_id"))),
    )


def _to_report_detail(
    raw: dict[str, Any],
    *,
    project_root: Path,
    validation_index: _ValidationIndex | None = None,
) -> ReportDetail:
    runs = list(raw.get("runs") or [])
    index = validation_index if validation_index is not None else _empty_validation_index()
    summary = _to_report_summary(
        raw,
        project_root=project_root,
        runs=runs,
        validation_index=index,
    )
    assay_groups = _group_report_assays(runs, validation_index=index)
    return ReportDetail(
        report_id=summary.report_id,
        job_id=summary.job_id,
        pdf_path=summary.pdf_path,
        file_name=summary.file_name,
        current_pdf_path=summary.current_pdf_path,
        ingestion_id=summary.ingestion_id,
        path_status=summary.path_status,
        assay_groups=assay_groups,
        pdf_sha256=summary.pdf_sha256,
        earliest_created_at=summary.earliest_created_at,
        latest_created_at=summary.latest_created_at,
        device_ids=summary.device_ids,
        display_status=summary.display_status,
        archive_status=summary.archive_status,
        path_available=summary.path_available,
        validation_status=summary.validation_status,
        report_status=summary.report_status,
        store_path=str(raw.get("store_path") or ""),
    )


def _group_report_assays(
    rows: list[dict[str, Any]],
    *,
    validation_index: _ValidationIndex | None = None,
) -> tuple[ReportAssayGroup, ...]:
    index = validation_index if validation_index is not None else _empty_validation_index()
    by_assay: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        assay_key = str(row.get("assay_key") or "")
        by_assay.setdefault(assay_key, []).append(row)
    groups: list[ReportAssayGroup] = []
    for assay_key in sorted(by_assay.keys(), key=str.casefold):
        assay_rows = by_assay[assay_key]
        first = assay_rows[0]
        occurrences: list[ReportRunOccurrence] = []
        for row in assay_rows:
            payload = dict(row.get("payload") or {})
            fields = tuple(
                ReportFieldValue(field_key=str(key), value=_stringify_value(value))
                for key, value in sorted(payload.items(), key=lambda item: str(item[0]).casefold())
            )
            run_id = row.get("id")
            run_key = int(run_id) if run_id is not None else None
            ambiguous = run_key is not None and run_key in index.ambiguous_run_ids
            current_record = None if ambiguous or run_key is None else index.latest_by_run_id.get(run_key)
            if current_record is not None and not _validation_matches_row(current_record, row):
                ambiguous = True
                current_record = None
            history_records = () if ambiguous or run_key is None else index.history_by_run_id.get(run_key, ())
            occurrences.append(
                ReportRunOccurrence(
                    run_id=run_key,
                    without_statistics=not eligible_for_statistics(row), failure_review=row.get("failure_review"),
                    lot_id=str(row.get("lot_id") or ""),
                    charge=str(row.get("charge") or row.get("lot_id") or ""),
                    device_id=str(row.get("device_id") or ""),
                    dedupe_key=str(row.get("dedupe_key") or ""),
                    created_at=str(row.get("created_at") or ""),
                    fields=fields,
                    payload_parse_error=row.get("payload_parse_error"),
                    current_validation=_to_validation_item(current_record) if current_record is not None else None,
                    validation_history=tuple(_to_validation_item(item) for item in history_records),
                    validation_ambiguous=ambiguous,
                    revision_id=int(row.get("revision_id") or 0),
                    selection_token=str(row.get("selection_token") or ""),
                    store_path=str(row.get("store_path") or ""),
                    reanalysis_pending=row.get("pending_revision") is not None,
                    missing_fields=tuple(row.get("missing_fields") or ()),
                    assay_name=str(row.get("_assay_name") or "Assayname fehlt"),
                )
            )
        groups.append(
            ReportAssayGroup(
                assay_key=assay_key,
                ruleset_file=str(first.get("ruleset_file") or ""),
                occurrences=tuple(occurrences),
                assay_display_label=" / ".join(dict.fromkeys(str(row.get("_assay_name") or "Assayname fehlt") for row in assay_rows)),
            )
        )
    return tuple(groups)


def _stringify_value(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "False" if value is False else "True"
    if isinstance(value, str):
        return value
    return str(value)


def _format_comparison_value(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "False" if value is False else "True"
    return str(value)


def _to_duplicate_candidate_item(row: dict[str, object]) -> DuplicateCandidateItem:
    dedupe_basis = row.get("dedupe_basis")
    candidate_meta = row.get("meta")
    return DuplicateCandidateItem(
        candidate_id=int(row.get("candidate_id") or row.get("id") or 0),
        status=str(row.get("status") or ""),
        assay_key=str(row.get("assay_key") or ""),
        dedupe_key=str(row.get("dedupe_key") or ""),
        existing_run_id=int(row.get("existing_run_id") or 0),
        detected_at=str(row.get("detected_at") or ""),
        device_id=str(row.get("device_id") or ""),
        dedupe_version=str(row.get("dedupe_version") or ""),
        pdf_sha256=str(row.get("pdf_sha256") or ""),
        assay_block_hash=str(row.get("assay_block_hash") or ""),
        decision_at=str(row.get("decision_at") or ""),
        decision_by=str(row.get("decision_by") or ""),
        decision_note=str(row.get("decision_note") or ""),
        dedupe_basis=dict(dedupe_basis) if isinstance(dedupe_basis, dict) else {},
        candidate_meta=dict(candidate_meta) if isinstance(candidate_meta, dict) else {},
        assay_name=str(row.get("_assay_name") or "Assayname fehlt"),
    )


def _to_duplicate_existing_run(row: dict[str, object]) -> DuplicateExistingRunItem | None:
    if not row:
        return None
    run_id = row.get("run_id")
    if run_id in (None, "", 0):
        return None
    dedupe_basis = row.get("dedupe_basis")
    return DuplicateExistingRunItem(
        run_id=int(run_id),
        job_id=str(row.get("job_id") or ""),
        pdf_path=str(row.get("pdf_path") or ""),
        assay_key=str(row.get("assay_key") or ""),
        lot_id=str(row.get("lot_id") or ""),
        charge=str(row.get("lot_id") or ""),
        dedupe_key=str(row.get("dedupe_key") or ""),
        device_id=str(row.get("device_id") or ""),
        dedupe_version=str(row.get("dedupe_version") or ""),
        created_at=str(row.get("created_at") or ""),
        dedupe_basis=dict(dedupe_basis) if isinstance(dedupe_basis, dict) else {},
        assay_name=str(row.get("_assay_name") or "Assayname fehlt"),
    )


def _to_field_comparison(raw: object) -> tuple[DuplicateFieldComparisonItem, ...]:
    if not isinstance(raw, list):
        return ()
    items: list[DuplicateFieldComparisonItem] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        if "changed" in entry:
            changed = bool(entry["changed"])
        elif "same" in entry:
            changed = not bool(entry["same"])
        else:
            changed = False
        existing_raw = entry.get("existing")
        if existing_raw is None:
            existing_raw = entry.get("existing_value")
        candidate_raw = entry.get("candidate")
        if candidate_raw is None:
            candidate_raw = entry.get("candidate_value")
        items.append(
            DuplicateFieldComparisonItem(
                field_key=str(entry.get("field") or entry.get("field_key") or ""),
                existing_value=_format_comparison_value(existing_raw),
                candidate_value=_format_comparison_value(candidate_raw),
                changed=changed,
            )
        )
    return tuple(items)


def _to_run_item(row: dict[str, Any], *, project_root: Path) -> ResultRunItem:
    run_id = row.get("id")
    job_id = str(row.get("job_id") or "")
    pdf_path = str(row.get("pdf_path") or "")
    path_info = resolve_current_path(project_root, job_id, pdf_path)
    return ResultRunItem(
        id=int(run_id) if run_id is not None else None,
        job_id=job_id,
        pdf_path=pdf_path,
        assay_key=str(row.get("assay_key") or ""),
        lot_id=str(row.get("lot_id") or ""),
        charge=str(row.get("charge") or row.get("lot_id") or ""),
        dedupe_key=str(row.get("dedupe_key") or ""),
        device_id=str(row.get("device_id") or ""),
        dedupe_version=str(row.get("dedupe_version") or ""),
        pdf_sha256=str(row.get("pdf_sha256") or ""),
        assay_block_hash=str(row.get("assay_block_hash") or ""),
        ruleset_file=str(row.get("ruleset_file") or ""),
        created_at=str(row.get("created_at") or ""),
        payload=dict(row.get("payload") or {}),
        dedupe_basis=dict(row.get("dedupe_basis") or {}),
        result_date=str(row.get("result_date") or ""),
        payload_parse_error=row.get("payload_parse_error"),
        dedupe_basis_parse_error=row.get("dedupe_basis_parse_error"),
        source_pdf_path=path_info.source_pdf_path,
        current_pdf_path=path_info.current_pdf_path,
        ingestion_id=path_info.ingestion_id,
        path_status=path_info.path_status,
        revision_id=int(row.get("revision_id") or 0),
        selection_token=str(row.get("selection_token") or ""),
        revision_history=tuple(row.get("result_revisions") or ()),
        selection_history=tuple(row.get("result_selections") or ()),
        revision_error=str(row.get("revision_error") or ""),
        assay_name=str(row.get("_assay_name") or "Assayname fehlt"),
    )
