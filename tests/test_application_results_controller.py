from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from src.application.api import PathOpenError, ReportNotFoundError, ResultsController, create_desktop_services


def test_assay_names_follow_selected_original_then_job_evidence_and_catalog(tmp_path, monkeypatch):
    import copy
    from types import SimpleNamespace
    import src.application.results_controller as owner
    rows = [
        {"id": 1, "assay_key": "same", "revision_id": 2, "source_provenance": {"ruleset": {"assay_name": "Original"}},
         "result_revisions": [{"revision_id": 2, "result": {"ruleset": {"assay_name": "Gewählter Vollname"}}}],
         "pending_revision": {"result": {"ruleset": {"assay_name": "Offener Kandidat"}}}},
        {"id": 2, "assay_key": "same", "source_provenance": {"ruleset": {"assay_name": "Original"}}},
        {"id": 3, "assay_key": "same", "job_id": "job"},
        {"id": 4, "assay_key": "catalog"}, {"id": 5, "assay_key": "missing"},
    ]
    before = copy.deepcopy(rows)
    monkeypatch.setattr(owner, "list_result_runs", lambda *args, **kwargs: {"runs": rows, "limit": 500})
    def job_evidence(project_root, job_id, *, include_context):
        assert (project_root, job_id, include_context) == (tmp_path, "job", False)
        return SimpleNamespace(state_available=True, steps=[
            {"writes": [{"assay_key": "same", "assay_name": "Gespeicherter Writername"}]},
            {"assays": [{"assay_key": "same", "assay_name": "Splittername"}]}])
    monkeypatch.setattr(owner, "get_job_evidence", job_evidence)
    catalog_kinds = []
    monkeypatch.setattr(owner.RuleSuiteController, "list_inventory", lambda self, kind: catalog_kinds.append(kind) or
        [SimpleNamespace(assay_key="catalog", assay_name="Katalogvollname")])
    controller = ResultsController(tmp_path, settings_provider=lambda: SimpleNamespace(sqlite_path=str(tmp_path / "db")))
    listed = controller.list_runs().runs
    assert [row.assay_name for row in listed] == ["Gewählter Vollname", "Original", "Gespeicherter Writername", "Katalogvollname", "Assayname fehlt"]
    assert [row.assay_key for row in listed] == ["same", "same", "same", "catalog", "missing"]
    assert rows == before
    assert catalog_kinds == ["active"]


@pytest.mark.parametrize("writes,assays,expected", [
    (None, None, "Assay A"),
    (42, 0, "Assay A"),
    ({}, {"assay_key": "(1111)", "assay_name": "Kein Listeneintrag"}, "Assay A"),
    ("kein Array", "auch kein Array", "Assay A"),
    (True, False, "Assay A"),
    ([None, 7, "kein Objekt", [], {"assay_key": "(1111)", "assay_name": 99},
      {"assay_key": "(1111)", "assay_name": []}], [], "Assay A"),
    (None, [{"assay_key": "(1111)", "assay_name": "Splitterbeleg"}], "Splitterbeleg"),
    ([None, {"assay_key": "(1111)", "assay_name": " Writerbeleg "}],
     [{"assay_key": "(1111)", "assay_name": "Splitterbeleg"}], "Writerbeleg"),
    ([{"assay_key": "anderer Assay", "assay_name": "Fremder Name"}],
     [False, {"assay_key": "(1111)", "assay_name": None}, {"assay_key": "(1111)", "assay_name": "Splitterbeleg"}], "Splitterbeleg"),
    ([{"assay_key": "(1111)", "assay_name": " "}], [None, "kein Objekt"], "Assay A"),
])
def test_real_job_name_evidence_ignores_unusable_shapes_and_preserves_result_errors(tmp_path, writes, assays, expected):
    from src.application.api import DesktopSettings
    from src.jobcontroller.api import get_job_evidence
    from test_application_rules_controller import _setup_project
    root = _setup_project(tmp_path)
    database = root / "runs.sqlite3"
    _create_runs_db(database)
    jobs = root / "jobs"
    jobs.mkdir()
    for job_id in ("job1", "job2"):
        (jobs / f"{job_id}.json").write_text(json.dumps({"job_id": job_id, "status": "DONE",
            "steps": [None, {"step": "writer", "writes": writes}, {"step": "splitter", "assays": assays}]}), encoding="utf-8")
    paths = [database, *jobs.glob("*.json"), *(root / "rules").rglob("*.json")]
    before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths}
    evidence = get_job_evidence(root, "job1")
    assert evidence.state_available and evidence.steps[0]["writes"] == writes
    controller = ResultsController(root, settings_provider=lambda: DesktopSettings("sqlite", str(database)))
    runs = controller.list_runs().runs
    by_id = {row.id: row for row in runs}
    assert by_id[1].assay_name == expected
    assert by_id[2].assay_name == "Assayname fehlt"
    assert by_id[2].payload_parse_error and by_id[1].assay_key == "(1111)"
    assert {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths} == before


def _create_runs_db(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(
            """
            CREATE TABLE runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT,
                pdf_path TEXT,
                assay_key TEXT,
                lot_id TEXT,
                dedupe_key TEXT,
                device_id TEXT,
                dedupe_version TEXT,
                dedupe_basis_json TEXT,
                pdf_sha256 TEXT,
                assay_block_hash TEXT,
                ruleset_file TEXT,
                payload_json TEXT,
                created_at TEXT
            )
            """
        )
        conn.execute(
            """
            INSERT INTO runs (
                job_id, pdf_path, assay_key, lot_id, dedupe_key, device_id,
                dedupe_version, dedupe_basis_json, pdf_sha256, assay_block_hash,
                ruleset_file, payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "job1",
                "/tmp/a.pdf",
                "(1111)",
                "LOT-A",
                "K1",
                "dev1",
                "v1",
                json.dumps({"basis": "x"}),
                "sha",
                "block",
                "AssayA.json",
                json.dumps({"DATUM": "2026-01-01"}),
                "2026-01-01T10:00:00Z",
            ),
        )
        conn.execute(
            """
            INSERT INTO runs (
                job_id, pdf_path, assay_key, lot_id, dedupe_key, device_id,
                payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "job2",
                "/tmp/b.pdf",
                "(2222)",
                "LOT-B",
                "K2",
                "dev2",
                "{invalid",
                "2026-01-02T10:00:00Z",
            ),
        )
        conn.commit()
    finally:
        conn.close()


def test_missing_db_is_not_created(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    db = root / "missing.sqlite3"
    services = create_desktop_services(root)
    services.settings.save(
        services.settings.load().__class__(
            output_mode="both",
            sqlite_path=str(db),
            watch_input_path=str(root / "input" / "watch"),
            device_id=None,
        )
    )
    services = create_desktop_services(root)

    status = services.results.get_store_status()
    assert status.available is False
    assert not db.exists()


def test_results_read_only_list_and_detail(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    _create_runs_db(db)

    settings = create_desktop_services(root).settings
    settings.save(
        settings.load().__class__(
            output_mode="both",
            sqlite_path=str(db),
            watch_input_path=str(root / "input" / "watch"),
            device_id=None,
        )
    )
    services = create_desktop_services(root)

    status = services.results.get_store_status()
    assert status.available is True

    assays = services.results.list_assays()
    assert [item.assay_key for item in assays] == ["(1111)", "(2222)"]

    charges = services.results.list_charges("(1111)")
    assert charges[0].lot_id == "LOT-A"

    all_runs = services.results.list_runs(limit=1)
    assert all_runs.total_returned == 1
    assert all_runs.truncated is True

    detail = services.results.get_run_detail(2)
    assert detail is not None
    assert detail.payload_parse_error


def test_results_uses_updated_sqlite_path_without_service_rebuild(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    first_db = root / "first.sqlite3"
    second_db = root / "second.sqlite3"
    _create_runs_db(first_db)

    services = create_desktop_services(root)
    services.settings.save(
        services.settings.load().__class__(
            output_mode="both",
            sqlite_path=str(first_db),
            watch_input_path=str(root / "input" / "watch"),
            device_id=None,
        )
    )

    assert services.results.get_store_status().available is True
    assert len(services.results.list_assays()) == 2

    _create_runs_db(second_db)
    services.settings.save(
        services.settings.load().__class__(
            output_mode="both",
            sqlite_path=str(second_db),
            watch_input_path=str(root / "input" / "watch"),
            device_id=None,
        )
    )

    status = services.results.get_store_status()
    assert status.path == str(second_db)
    assert status.available is True
    assert len(services.results.list_assays()) == 2


@pytest.mark.parametrize("limit, expected_jobs", [(1, ["job2"]), (10, ["job2", "job1"]), (None, ["job2", "job1"])])
def test_list_recent_reports_reads_one_snapshot_and_scans_ledgers_once(tmp_path, monkeypatch, limit, expected_jobs):
    from unittest.mock import Mock

    import src.application.results_controller as owner
    import src.ingestion.service as ingestion
    import src.resultstore.sqlite_store as resultstore

    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    _create_runs_db(db)
    services = _configure_results_services(root, db)
    grouped = Mock(wraps=resultstore._group_runs_into_reports)
    queue = Mock(wraps=owner.list_jobs)
    ledger = Mock(wraps=ingestion.list_records)
    monkeypatch.setattr(resultstore, "_group_runs_into_reports", grouped)
    monkeypatch.setattr(owner, "list_jobs", queue)
    monkeypatch.setattr(ingestion, "list_records", ledger)

    reports = services.results.list_recent_reports(limit=limit)

    assert [item.job_id for item in reports] == expected_jobs
    assert [(item.run_count, item.assay_count) for item in reports] == [(1, 1)] * len(expected_jobs)
    grouped.assert_called_once()
    queue.assert_called_once_with(str(root), create_missing=False)
    ledger.assert_called_once_with(root)


def test_report_id_legacy_fallback_without_job_id(tmp_path: Path) -> None:
    from src.resultstore.api import compute_report_id

    pdf_path = str((tmp_path / "legacy.pdf").resolve(strict=False))
    report_id = compute_report_id("", pdf_path=pdf_path, created_at="2026-01-01T10:00:00Z")
    assert report_id == compute_report_id("", pdf_path=pdf_path, created_at="2026-01-01T10:00:00+00:00")
    assert report_id == compute_report_id("", pdf_path=pdf_path, created_at="2026-01-01T10:00:00")


def test_get_report_detail_groups_assay_fields(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    _create_runs_db(db)
    services = create_desktop_services(root)
    services.settings.save(
        services.settings.load().__class__(
            output_mode="both",
            sqlite_path=str(db),
            watch_input_path=str(root / "input" / "watch"),
            device_id=None,
        )
    )
    services = create_desktop_services(root)
    report_id = next(item.report_id for item in services.results.list_recent_reports(limit=10) if item.job_id == "job1")

    detail = services.results.get_report_detail(report_id)
    assert detail is not None
    assert detail.assay_groups
    assay_group = next(group for group in detail.assay_groups if group.assay_key == "(1111)")
    assert assay_group.occurrences
    assert assay_group.occurrences[0].fields
    assert assay_group.occurrences[0].fields[0].field_key == "DATUM"


def test_open_report_pdf_uses_injected_opener(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    pdf = root / "current.pdf"
    pdf.write_bytes(b"pdf")
    _create_runs_db_with_pdf(db, str(pdf))
    services = create_desktop_services(root)
    services.settings.save(
        services.settings.load().__class__(
            output_mode="both",
            sqlite_path=str(db),
            watch_input_path=str(root / "input" / "watch"),
            device_id=None,
        )
    )
    opened: list[str] = []

    def fake_opener(path: str) -> None:
        opened.append(path)

    controller = ResultsController(root, settings_provider=services.settings.load, path_opener=fake_opener)
    report_id = controller.list_recent_reports(limit=1)[0].report_id
    opened_path = controller.open_report_pdf(report_id)
    assert opened == [str(pdf.resolve(strict=False))]
    assert opened_path == str(pdf.resolve(strict=False))


def test_open_report_pdf_raises_report_not_found(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    services = create_desktop_services(root)
    with pytest.raises(ReportNotFoundError):
        services.results.open_report_pdf("does-not-exist")


def _create_runs_db_with_pdf(path: Path, pdf_path: str, *, job_id: str = "job1") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(
            """
            CREATE TABLE runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT,
                pdf_path TEXT,
                assay_key TEXT,
                lot_id TEXT,
                dedupe_key TEXT,
                device_id TEXT,
                dedupe_version TEXT,
                dedupe_basis_json TEXT,
                pdf_sha256 TEXT,
                assay_block_hash TEXT,
                ruleset_file TEXT,
                payload_json TEXT,
                created_at TEXT
            )
            """
        )
        conn.execute(
            """
            INSERT INTO runs (
                job_id, pdf_path, assay_key, lot_id, dedupe_key, device_id,
                dedupe_version, dedupe_basis_json, pdf_sha256, assay_block_hash,
                ruleset_file, payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job_id,
                pdf_path,
                "(1111)",
                "LOT-A",
                "K1",
                "dev1",
                "v1",
                json.dumps({"basis": "x"}),
                "sha",
                "block",
                "AssayA.json",
                json.dumps({"DATUM": "2026-01-01"}),
                "2026-01-01T10:00:00Z",
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _configure_results_services(root: Path, db: Path):
    services = create_desktop_services(root)
    services.settings.save(
        services.settings.load().__class__(
            output_mode="both",
            sqlite_path=str(db),
            watch_input_path=str(root / "input" / "watch"),
            device_id=None,
        )
    )
    return create_desktop_services(root)


def test_one_job_with_different_pdf_paths_is_one_report(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    _create_runs_db(db)
    conn = sqlite3.connect(str(db))
    conn.execute(
        "UPDATE runs SET job_id = 'job1', pdf_path = '/tmp/other.pdf' WHERE id = 2"
    )
    conn.commit()
    conn.close()
    services = _configure_results_services(root, db)
    reports = services.results.list_recent_reports(limit=10)
    job_reports = [item for item in reports if item.job_id == "job1"]
    assert len(job_reports) == 1
    assert job_reports[0].run_count == 2


def test_report_detail_keeps_all_repeated_assay_occurrences(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    _create_runs_db(db)
    conn = sqlite3.connect(str(db))
    conn.execute(
        """
        INSERT INTO runs (
            job_id, pdf_path, assay_key, lot_id, dedupe_key, device_id,
            payload_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "job1",
            "/tmp/a.pdf",
            "(1111)",
            "LOT-C",
            "K3",
            "dev1",
            json.dumps({"DATUM": "2026-01-03"}),
            "2026-01-03T10:00:00Z",
        ),
    )
    conn.commit()
    conn.close()
    services = _configure_results_services(root, db)
    report_id = next(item.report_id for item in services.results.list_recent_reports(limit=10) if item.job_id == "job1")
    detail = services.results.get_report_detail(report_id)
    assert detail is not None
    group = next(group for group in detail.assay_groups if group.assay_key == "(1111)")
    assert len(group.occurrences) == 2
    lots = {item.lot_id for item in group.occurrences}
    assert lots == {"LOT-A", "LOT-C"}


def test_report_with_more_than_twenty_runs_stays_complete(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    _create_runs_db(db)
    conn = sqlite3.connect(str(db))
    for idx in range(25):
        conn.execute(
            """
            INSERT INTO runs (
                job_id, pdf_path, assay_key, lot_id, dedupe_key, device_id,
                payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "job-big",
                "/tmp/big.pdf",
                "(1111)",
                f"LOT-{idx}",
                f"K{idx}",
                "dev1",
                json.dumps({"idx": idx}),
                f"2026-02-{idx + 1:02d}T10:00:00Z",
            ),
        )
    conn.commit()
    conn.close()
    services = _configure_results_services(root, db)
    report_id = next(item.report_id for item in services.results.list_recent_reports(limit=50) if item.job_id == "job-big")
    detail = services.results.get_report_detail(report_id)
    assert detail is not None
    group = next(group for group in detail.assay_groups if group.assay_key == "(1111)")
    assert len(group.occurrences) == 25


def test_old_report_remains_addressable_beyond_recent_rows(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    _create_runs_db(db)
    conn = sqlite3.connect(str(db))
    conn.execute(
        """
        INSERT INTO runs (
            job_id, pdf_path, assay_key, lot_id, dedupe_key, device_id,
            payload_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "job-old",
            "/tmp/old.pdf",
            "(9999)",
            "LOT-OLD",
            "KOLD",
            "dev-old",
            json.dumps({"DATUM": "2020-01-01"}),
            "2020-01-01T10:00:00Z",
        ),
    )
    for idx in range(2100):
        conn.execute(
            """
            INSERT INTO runs (
                job_id, pdf_path, assay_key, lot_id, dedupe_key, device_id,
                payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"noise-{idx}",
                f"/tmp/noise-{idx}.pdf",
                "(2222)",
                "LOT-N",
                f"N{idx}",
                "dev-noise",
                "{}",
                f"2026-03-{idx % 28 + 1:02d}T10:00:00Z",
            ),
        )
    conn.commit()
    conn.close()
    services = _configure_results_services(root, db)
    detail = services.results.get_report_detail("job-old")
    assert detail is not None
    assert detail.job_id == "job-old"
    assert detail.assay_groups[0].assay_key == "(9999)"


def test_duplicate_field_comparison_preserves_falsy_values() -> None:
    from src.application.results_controller import _to_field_comparison

    rows = _to_field_comparison(
        [
            {"field": "count", "existing": 0, "candidate": 0, "same": True},
            {"field": "flag", "existing": False, "candidate": True, "same": False},
        ]
    )
    assert rows[0].existing_value == "0"
    assert rows[0].candidate_value == "0"
    assert rows[0].changed is False
    assert rows[1].existing_value == "False"
    assert rows[1].candidate_value == "True"
    assert rows[1].changed is True


def test_report_status_uses_queue_failed_not_done(tmp_path: Path) -> None:
    from src.jobqueue.api import claim_next_job, enqueue_pdf_job, mark_job_failed

    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    pdf = root / "fail.pdf"
    pdf.write_bytes(b"fail")
    job = enqueue_pdf_job(str(root), str(pdf), source="test-app-manual")
    claimed = claim_next_job(str(root), "w-test")
    assert claimed is not None
    mark_job_failed(str(root), job.job_id, worker_id="w-test", error="validation_failed")
    _create_runs_db_with_pdf(db, str(pdf), job_id=job.job_id)
    services = _configure_results_services(root, db)
    report = services.results.list_recent_reports(limit=1)[0]
    assert report.display_status == "Verarbeitung fehlgeschlagen"


def test_report_status_ledger_failed_without_queue_is_not_done(tmp_path: Path) -> None:
    import json

    from src.ingestion.api import SOURCE_MANUAL, register_import
    from src.jobqueue.api import enqueue_pdf_job

    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    pdf = root / "ledger-fail.pdf"
    pdf.write_bytes(b"ledger-fail")

    def enqueue(pdf_path: str, source: str, expected_sha256: str | None):
        return enqueue_pdf_job(str(root), pdf_path, source=source, expected_sha256=expected_sha256)

    record = register_import(
        root,
        str(pdf),
        source_kind=SOURCE_MANUAL,
        enqueue=enqueue,
        source_label="manual",
    ).record
    for queue_file in (root / "jobs" / "queue").glob("*.json"):
        queue_file.unlink()
    ledger_path = root / "storage" / "ingestion" / f"{record.ingestion_id}.json"
    payload = json.loads(ledger_path.read_text(encoding="utf-8"))
    payload["processing_status"] = "FAILED"
    ledger_path.write_text(json.dumps(payload), encoding="utf-8")
    _create_runs_db_with_pdf(db, str(pdf), job_id=record.processing_job_id)
    services = _configure_results_services(root, db)
    report = services.results.list_recent_reports(limit=1)[0]
    assert report.display_status == "Verarbeitung fehlgeschlagen"


def test_report_status_empty_job_id_legacy_without_queue_or_ledger_is_done(tmp_path: Path, monkeypatch) -> None:
    import src.application.results_controller as owner

    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    pdf = root / "legacy-done.pdf"
    pdf.write_bytes(b"legacy")
    _create_runs_db_with_pdf(db, str(pdf), job_id="")
    services = _configure_results_services(root, db)
    monkeypatch.setattr(owner, "list_jobs", lambda *a, **k: pytest.fail("A legacy report does not need the queue"))
    report = services.results.list_recent_reports(limit=1)[0]
    assert report.job_id == ""
    assert report.display_status == "Fertig"
    assert report.path_available is True


def test_report_status_job_id_without_queue_or_ledger_is_unknown(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    pdf = root / "orphan-job.pdf"
    pdf.write_bytes(b"orphan")
    _create_runs_db_with_pdf(db, str(pdf), job_id="orphan-job")
    services = _configure_results_services(root, db)
    report = services.results.list_recent_reports(limit=1)[0]
    assert report.job_id == "orphan-job"
    assert report.display_status == "Unbekannt"


def test_report_open_uses_archived_current_path(tmp_path: Path, monkeypatch) -> None:
    import json

    from src.ingestion.api import SOURCE_MANUAL, register_import
    from src.jobqueue.api import claim_next_job, enqueue_pdf_job

    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    backup = root / "backup"
    backup.mkdir()
    pdf = root / "watch" / "archived.pdf"
    pdf.parent.mkdir(parents=True)
    pdf.write_bytes(b"archived")

    def enqueue(pdf_path: str, source: str, expected_sha256: str | None):
        return enqueue_pdf_job(str(root), pdf_path, source=source, expected_sha256=expected_sha256)

    record = register_import(
        root,
        str(pdf),
        source_kind=SOURCE_MANUAL,
        enqueue=enqueue,
        source_label="manual",
    ).record
    _create_runs_db_with_pdf(db, str(pdf), job_id=record.processing_job_id)
    services = _configure_results_services(root, db)
    before = services.results.list_recent_reports(limit=1)[0]
    assert before.current_pdf_path == str(pdf)
    assert before.display_status == "Wartet"
    assert claim_next_job(str(root), "w-test") is not None
    archived = backup / "archived.pdf"
    archived.write_bytes(b"archived")
    ledger_path = root / "storage" / "ingestion" / f"{record.ingestion_id}.json"
    payload = json.loads(ledger_path.read_text(encoding="utf-8"))
    payload["current_path"] = str(archived)
    payload["archive_status"] = "ARCHIVED"
    ledger_path.write_text(json.dumps(payload), encoding="utf-8")
    pdf.unlink()
    report = services.results.list_recent_reports(limit=1)[0]
    assert report.current_pdf_path == str(archived)
    assert report.display_status == "Wird verarbeitet"
    assert report.path_available is True
    assert Path(report.current_pdf_path).is_file()
    opened: list[str] = []

    def fake_opener(path: str) -> None:
        opened.append(path)

    controller = ResultsController(root, settings_provider=services.settings.load, path_opener=fake_opener)
    opened_path = controller.open_report_pdf(report.report_id)
    assert opened == [str(archived.resolve(strict=False))]
    rendered = []
    monkeypatch.setattr("src.application.results_controller.render_pdf_page", lambda *args, **kwargs: rendered.append((args, kwargs)) or "page")
    assert controller.render_report_pdf_page(report.report_id, page_index=1, zoom=1.5) == "page"
    assert rendered == [((report.report_id, str(archived.resolve(strict=False))), {"page_index": 1, "zoom": 1.5})]


def test_report_ambiguous_path_blocks_open(tmp_path: Path) -> None:
    import uuid

    from src.application.api import PathOpenError
    from src.ingestion.api import SOURCE_MANUAL, register_import
    from src.ingestion.store import save_record, update_record
    from src.jobqueue.api import enqueue_pdf_job

    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    pdf = root / "ambiguous.pdf"
    pdf.write_bytes(b"ambiguous")

    def enqueue(pdf_path: str, source: str, expected_sha256: str | None):
        return enqueue_pdf_job(str(root), pdf_path, source=source, expected_sha256=expected_sha256)

    first = register_import(
        root,
        str(pdf),
        source_kind=SOURCE_MANUAL,
        enqueue=enqueue,
        source_label="manual",
    ).record
    duplicate = update_record(first, ingestion_id=str(uuid.uuid4()))
    save_record(root, duplicate)
    _create_runs_db_with_pdf(db, str(pdf), job_id=first.processing_job_id)
    services = _configure_results_services(root, db)
    report = services.results.list_recent_reports(limit=1)[0]
    assert report.path_status == "ambiguous"
    assert report.ingestion_id == ""
    detail = services.results.get_report_detail(report.report_id)
    assert detail is not None
    assert detail.path_status == "ambiguous"
    assert detail.archive_status == ""
    with pytest.raises(PathOpenError, match="report_pdf_ambiguous"):
        services.results.open_report_pdf(report.report_id)
    from src.application.api import PdfPreviewError

    with pytest.raises(PdfPreviewError, match="nicht eindeutig"):
        services.results.render_report_pdf_page(report.report_id)


def _duplicate_ruleset() -> "RuleSet":
    from src.ruleresolver.model import RuleSet

    return RuleSet(
        assay_key="(1111)",
        ruleset_file="Test.json",
        data={"assay_name": "AssayA", "lot_rule": {}, "extract_rules": {}, "excel_rules": {}},
    )


def _accepted_alias_duplicate(root: Path):
    from src.dbwriter.api import append_result_revision, write_record_sqlite
    from src.extractor.api import AssayRecord
    from src.resultstore.api import get_result_run
    from test_result_revisions import _choose, _rule
    root.mkdir(parents=True, exist_ok=True)
    path = root / "selected-duplicate.sqlite3"
    spec = {"driver": "sqlite", "path": str(path)}
    rules = _rule("value")
    original = {"value": "1", "zero": 0, "flag": False, "nullable": None}
    selected = {**original, "value": "2"}
    first = write_record_sqlite(AssayRecord("A", "L1", "original-key", original, "original-device"), rules,
        str(path), job_id="original-job", pdf_sha256="a" * 64, assay_block_hash="b" * 64)
    state = get_result_run(spec, first.run_id)
    snapshot = {"assay_key": "A", "lot_id": "L2", "device_id": "original-device", "dedupe_key": "selected-key",
        "dedupe_version": "v2", "dedupe_basis": {"device_id": "original-device"}, "payload": selected,
        "ruleset_file": "A.json", "ruleset": rules.data, "rule_sha256": "c" * 64, "source_verified": True, "error": ""}
    revision = append_result_revision(str(path), first.run_id, expected_selection_token=state["selection_token"],
        request_id="accept-candidate", snapshot=snapshot, created_by="RR")
    _choose(path, first.run_id, revision["revision_id"])
    duplicate = write_record_sqlite(AssayRecord("A", "L2", "selected-key", selected, "original-device",
        dedupe_version="v2", dedupe_basis={"device_id": "original-device"}), rules, str(path), job_id="duplicate-job",
        pdf_sha256="d" * 64, assay_block_hash="e" * 64)
    assert duplicate.status == "duplicate_pending" and duplicate.existing_run_id == first.run_id
    return path, spec, first.run_id, duplicate.duplicate_candidate_id, snapshot


def test_duplicate_detail_follows_accepted_projection_not_original_or_pending_and_never_writes(tmp_path):
    import hashlib
    from src.application.api import DesktopSettings
    from src.dbwriter.api import append_result_revision
    from src.resultstore.api import get_result_run
    path, spec, run_id, candidate_id, snapshot = _accepted_alias_duplicate(tmp_path)
    controller = ResultsController(tmp_path, settings_provider=lambda: DesktopSettings("sqlite", str(path)))
    original = get_result_run(spec, run_id)["original_result"]
    for pending in (False, True):
        if pending:
            state = get_result_run(spec, run_id)
            append_result_revision(str(path), run_id, expected_selection_token=state["selection_token"], request_id="newer-pending",
                snapshot={**snapshot, "lot_id": "L3", "dedupe_key": "pending-key", "payload": {**snapshot["payload"], "value": "3"}}, created_by="RR")
        state = get_result_run(spec, run_id)
        before = hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns
        detail = controller.get_duplicate_candidate_detail(candidate_id)
        assert detail.existing.run_id == run_id and detail.existing.lot_id == detail.existing.charge == "L2"
        assert detail.existing.job_id == original["job_id"] and detail.existing.pdf_path == original["pdf_path"]
        assert detail.existing.created_at == original["created_at"]
        assert detail.existing.dedupe_key == "selected-key" and detail.existing.dedupe_version == "v2"
        assert detail.existing.dedupe_basis == snapshot["dedupe_basis"]
        rows = {row.field_key: row for row in detail.field_comparison}
        assert {key: (row.existing_value, row.candidate_value, row.changed) for key, row in rows.items()} == {
            "value": ("2", "2", False), "zero": ("0", "0", False), "flag": ("False", "False", False), "nullable": ("", "", False)}
        assert get_result_run(spec, run_id) == state and state["original_result"] == original
        assert (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns) == before


def test_duplicate_detail_captures_one_store_with_same_ids_in_another_store(tmp_path):
    import hashlib
    from src.application.api import DesktopSettings

    first, _, run_id, candidate_id, _ = _accepted_alias_duplicate(tmp_path / "first")
    second, _, other_run_id, other_candidate_id, _ = _accepted_alias_duplicate(tmp_path / "second")
    assert (run_id, candidate_id) == (other_run_id, other_candidate_id)
    reads = []

    def settings():
        path = first if not reads else second
        reads.append(path)
        return DesktopSettings("sqlite", str(path))

    before = [(hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns) for path in (first, second)]
    detail = ResultsController(tmp_path, settings_provider=settings).get_duplicate_candidate_detail(candidate_id)
    assert reads == [first]
    assert detail.existing.run_id == run_id and detail.existing.lot_id == "L2"
    assert all(not field.changed for field in detail.field_comparison)
    assert [(hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns) for path in (first, second)] == before


def test_duplicate_explicit_store_blocks_current_store_switch_with_colliding_ids(tmp_path):
    from src.application.api import DesktopSettings, ValidationConflictError
    from src.dbwriter.api import get_duplicate_candidate
    first, _, _, candidate_id, _ = _accepted_alias_duplicate(tmp_path / "first")
    second, _, _, other_id, _ = _accepted_alias_duplicate(tmp_path / "second")
    assert candidate_id == other_id
    selected = [second]
    controller = ResultsController(tmp_path, settings_provider=lambda: DesktopSettings("sqlite", str(selected[0])))
    before = {path: path.read_bytes() for path in (first, second)}
    for action in (lambda: controller.list_duplicate_candidates(store_path=str(first)),
                   lambda: controller.get_duplicate_candidate_detail(candidate_id, store_path=str(first)),
                   lambda: controller.discard_duplicate_candidate(candidate_id, store_path=str(first))):
        with pytest.raises(ValidationConflictError, match="Ergebnisspeicher"):
            action()
    assert {path: path.read_bytes() for path in (first, second)} == before
    selected[0] = first
    assert controller.list_duplicate_candidates(store_path=str(first))[0].candidate_id == candidate_id
    assert controller.get_duplicate_candidate_detail(candidate_id, store_path=str(first)).candidate.candidate_id == candidate_id
    assert {path: path.read_bytes() for path in (first, second)} == before
    controller.discard_duplicate_candidate(candidate_id, store_path=str(first))
    assert get_duplicate_candidate(str(first), candidate_id)["candidate"]["status"] == "deleted"
    assert get_duplicate_candidate(str(second), other_id)["candidate"]["status"] == "pending"
    assert second.read_bytes() == before[second]
    selected[0] = second
    assert controller.list_duplicate_candidates()[0].candidate_id == other_id  # Legacy calls remain compatible.


def test_duplicate_controller_list_detail_and_discard(tmp_path: Path) -> None:
    from src.dbwriter.api import write_record_sqlite
    from src.extractor.model import AssayRecord

    root = tmp_path / "proj"
    root.mkdir()
    db = root / "results.sqlite3"
    ruleset = _duplicate_ruleset()
    record = AssayRecord(
        assay_key="(1111)",
        lot_id="LOT1",
        dedupe_key="T|2026-01-01|10:00:00",
        data={"test": "T", "date": "2026-01-01", "time": "10:00:00", "count": 0},
        device_id="dev1",
        dedupe_version="v2",
        dedupe_basis={"device_id": "dev1", "TEST": "T"},
    )
    duplicate = AssayRecord(
        assay_key="(1111)",
        lot_id="LOT1",
        dedupe_key="T|2026-01-01|10:00:00",
        data={"test": "T2", "date": "2026-01-01", "time": "10:00:00", "count": 0},
        device_id="dev1",
        dedupe_version="v2",
        dedupe_basis={"device_id": "dev1", "TEST": "T"},
    )
    first = write_record_sqlite(
        record,
        ruleset,
        str(db),
        job_id="j1",
        pdf_path="a.pdf",
        pdf_sha256="a" * 64,
        assay_block_hash="b" * 64,
    )
    second = write_record_sqlite(
        duplicate,
        ruleset,
        str(db),
        job_id="j2",
        pdf_path="b.pdf",
        pdf_sha256="c" * 64,
        assay_block_hash="d" * 64,
    )
    services = _configure_results_services(root, db)
    items = services.results.list_duplicate_candidates(status="pending")
    assert len(items) == 1
    item = items[0]
    assert item.dedupe_basis == {"device_id": "dev1", "TEST": "T"}
    assert item.pdf_sha256 == "c" * 64
    detail = services.results.get_duplicate_candidate_detail(int(second.duplicate_candidate_id))
    assert detail is not None
    assert detail.existing is not None
    assert detail.existing.run_id == int(first.run_id)
    assert detail.existing.job_id == "j1"
    assert detail.existing.dedupe_basis == {"device_id": "dev1", "TEST": "T"}
    assert detail.candidate.dedupe_basis == {"device_id": "dev1", "TEST": "T"}
    zero_field = next(row for row in detail.field_comparison if row.field_key == "count")
    assert zero_field.existing_value == "0"
    assert zero_field.candidate_value == "0"
    assert zero_field.changed is False
    result = services.results.discard_duplicate_candidate(int(second.duplicate_candidate_id), note="ignore")
    assert result.status == "deleted"
    assert services.results.list_duplicate_candidates(status="pending") == []


def _insert_same_job_runs(path: Path, *, count: int = 2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(
            """
            CREATE TABLE runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT,
                pdf_path TEXT,
                assay_key TEXT,
                lot_id TEXT,
                dedupe_key TEXT,
                device_id TEXT,
                payload_json TEXT,
                created_at TEXT
            )
            """
        )
        for index in range(count):
            conn.execute(
                """
                INSERT INTO runs (
                    job_id, pdf_path, assay_key, lot_id, dedupe_key, device_id,
                    payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "job-shared",
                    "/tmp/shared.pdf",
                    f"(assay-{index})",
                    f"LOT-{index}",
                    f"K{index}",
                    "dev1",
                    json.dumps({"DATUM": "2026-01-01", "WERT": index}),
                    "2026-01-01T10:00:00Z",
                ),
            )
        conn.commit()
    finally:
        conn.close()


def _runs_table_snapshot(path: Path) -> tuple[list[tuple[object, ...]], list[tuple[object, ...]]]:
    conn = sqlite3.connect(str(path))
    try:
        columns = conn.execute("PRAGMA table_info(runs)").fetchall()
        rows = conn.execute("SELECT * FROM runs ORDER BY id").fetchall()
    finally:
        conn.close()
    return columns, rows


def test_report_validation_status_partial_then_complete_and_runs_stay_unchanged(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    _insert_same_job_runs(db)
    before = _runs_table_snapshot(db)
    services = _configure_results_services(root, db)

    reports = services.results.list_recent_reports()
    assert len(reports) == 1
    assert reports[0].validation_status == "Unvalidiert"
    assert reports[0].report_status == "Unvalidiert"
    assert reports[0].display_status == "Unbekannt"

    detail = services.results.get_report_detail(reports[0].report_id)
    assert detail is not None
    run_ids = [occurrence.run_id for group in detail.assay_groups for occurrence in group.occurrences]
    assert run_ids == [1, 2]

    services.results.validate_report_run(detail.report_id, 1, "  AB ", " ok ")
    partial = services.results.list_recent_reports()[0]
    assert partial.validation_status == "Teilweise validiert"
    assert partial.report_status == "Teilweise validiert"

    services.results.validate_report_run(detail.report_id, 2, "AB")
    complete = services.results.get_report_detail(detail.report_id)
    assert complete is not None
    assert complete.validation_status == "Validiert"
    assert complete.report_status == "Validiert"
    validated = [
        occurrence.current_validation.operator_initials
        for group in complete.assay_groups
        for occurrence in group.occurrences
        if occurrence.current_validation is not None
    ]
    assert validated == ["AB", "AB"]
    assert _runs_table_snapshot(db) == before


def test_open_validation_cases_are_per_assay_run_and_refresh_after_validation(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    _insert_same_job_runs(db)
    services = _configure_results_services(root, db)

    open_cases = services.results.list_open_validation_cases()
    assert [(item.run_id, item.assay_key) for item in open_cases] == [(2, "(assay-1)"), (1, "(assay-0)")]
    assert all(not item.validation_ambiguous for item in open_cases)

    services.results.validate_report_run(open_cases[0].report_id, open_cases[0].run_id, "AB")
    assert [item.run_id for item in services.results.list_open_validation_cases()] == [1]


def test_exact_validation_case_shares_queue_projection_and_reads_completed_history_without_writes(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    _insert_same_job_runs(db)
    services = _configure_results_services(root, db)
    original = services.results.list_open_validation_cases()[0]
    before = db.read_bytes(), db.stat().st_mtime_ns
    assert services.results.get_validation_case(original.report_id, original.run_id, store_path=str(db)) == original
    assert (db.read_bytes(), db.stat().st_mtime_ns) == before
    first = services.results.validate_report_run(original.report_id, original.run_id, "AB", "first")
    corrected = services.results.correct_report_run(original.report_id, original.run_id, "CD", "explicit correction")
    before = db.read_bytes(), db.stat().st_mtime_ns
    completed = services.results.get_validation_case(original.report_id, original.run_id, store_path=str(db))
    assert completed.current_validation == corrected
    assert completed.validation_history == (first, corrected)
    assert completed.fields == original.fields and completed.store_path == str(db.resolve())
    assert [item.run_id for item in services.results.list_open_validation_cases(store_path=str(db))] == [1]
    assert set(services.results.list_recent_reports()[0].lot_ids) == {"LOT-0", "LOT-1"}
    assert (db.read_bytes(), db.stat().st_mtime_ns) == before


def test_exact_validation_case_captures_one_store_and_rejects_same_ids_in_another_store(tmp_path):
    from src.application.api import DesktopSettings, ValidationConflictError, ValidationInputError

    first_db, second_db = tmp_path / "first.sqlite3", tmp_path / "second.sqlite3"
    _insert_same_job_runs(first_db)
    _insert_same_job_runs(second_db)
    calls = []

    def settings():
        calls.append(True)
        return DesktopSettings("sqlite", str(first_db if len(calls) == 1 else second_db))

    controller = ResultsController(tmp_path, settings_provider=settings)
    case = controller.get_validation_case("job-shared", 1, store_path=str(first_db))
    assert case.run_id == 1 and case.store_path == str(first_db.resolve()) and len(calls) == 1
    before = (first_db.read_bytes(), second_db.read_bytes())
    with pytest.raises(ValidationConflictError):
        controller.get_validation_case("job-shared", 1, store_path=str(first_db))
    with pytest.raises(ValidationInputError, match="run_not_in_report"):
        controller.get_validation_case("job-shared", 99, store_path=str(second_db))
    with pytest.raises(ValidationInputError):
        controller.get_validation_case("job-shared", 1, store_path="")
    assert (first_db.read_bytes(), second_db.read_bytes()) == before


def test_report_list_detail_and_pdf_keep_displayed_store_with_colliding_ids(tmp_path, monkeypatch):
    from src.application.api import DesktopSettings, ReportPdfPage, ValidationConflictError
    import src.application.results_controller as owner

    first_db, second_db = tmp_path / "first.sqlite3", tmp_path / "second.sqlite3"
    first_pdf, second_pdf = tmp_path / "first.pdf", tmp_path / "second.pdf"
    first_pdf.write_bytes(b"first synthetic PDF source")
    second_pdf.write_bytes(b"second synthetic PDF source")
    _create_runs_db_with_pdf(first_db, str(first_pdf), job_id="same-report")
    _create_runs_db_with_pdf(second_db, str(second_pdf), job_id="same-report")
    current, settings_reads, opened, rendered = [first_db], [], [], []

    def settings():
        settings_reads.append(current[0])
        return DesktopSettings("sqlite", str(current[0]))

    def render(report, path, **options):
        rendered.append((report, path, options))
        return ReportPdfPage(report, options["page_index"], 2, options["zoom"], 1, 1, b"P6\n1 1\n255\n\xff\xff\xff")

    monkeypatch.setattr(owner, "render_pdf_page", render)
    controller = ResultsController(tmp_path, settings_provider=settings, path_opener=opened.append)
    before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in (first_db, second_db, first_pdf, second_pdf)}
    reports = controller.list_recent_reports(store_path=str(first_db))
    report = reports[0].report_id
    detail = controller.get_report_detail(report, store_path=str(first_db))
    assert detail.store_path == str(first_db.resolve()) and detail.current_pdf_path == str(first_pdf.resolve())
    assert detail.assay_groups[0].occurrences[0].store_path == detail.store_path
    assert controller.open_report_pdf(report, store_path=str(first_db)) == str(first_pdf.resolve())
    assert controller.render_report_pdf_page(report, store_path=str(first_db), page_index=1, zoom=1.5).page_index == 1
    assert settings_reads == [first_db] * 4
    current[0] = second_db
    for operation in (
        lambda: controller.list_recent_reports(store_path=str(first_db)),
        lambda: controller.get_report_detail(report, store_path=str(first_db)),
        lambda: controller.open_report_pdf(report, store_path=str(first_db)),
        lambda: controller.render_report_pdf_page(report, store_path=str(first_db)),
    ):
        with pytest.raises(ValidationConflictError):
            operation()
    assert opened == [str(first_pdf.resolve())] and len(rendered) == 1
    assert rendered[0] == (report, str(first_pdf.resolve()), {"page_index": 1, "zoom": 1.5})
    assert controller.list_recent_reports(store_path=str(second_db))[0].report_id == report
    assert controller.get_report_detail(report, store_path=str(second_db)).current_pdf_path == str(second_pdf.resolve())
    assert {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in before} == before
    assert not (tmp_path / "jobs").exists()


def test_exact_case_is_first_read_and_does_not_create_queue_or_change_store(tmp_path):
    from src.application.api import DesktopSettings

    db = tmp_path / "runs.sqlite3"
    _insert_same_job_runs(db)
    controller = ResultsController(tmp_path, settings_provider=lambda: DesktopSettings("sqlite", str(db)))
    before = db.read_bytes(), db.stat().st_mtime_ns, tuple(sorted(str(path) for path in tmp_path.rglob("*")))
    assert not (tmp_path / "jobs").exists()
    case = controller.get_validation_case("job-shared", 1, store_path=str(db))
    assert case.run_id == 1 and case.current_validation is None
    assert controller.list_open_validation_cases(store_path=str(db))
    assert (db.read_bytes(), db.stat().st_mtime_ns, tuple(sorted(str(path) for path in tmp_path.rglob("*")))) == before


def test_exact_case_exposes_nonterminal_source_without_enabling_activation(tmp_path):
    from src.application.api import DesktopSettings

    db = tmp_path / "runs.sqlite3"
    _insert_same_job_runs(db)
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    (jobs / "job-shared.json").write_text(json.dumps({"job_id": "job-shared", "status": "PENDING", "steps": []}), encoding="utf-8")
    controller = ResultsController(tmp_path, settings_provider=lambda: DesktopSettings("sqlite", str(db)))
    before = db.read_bytes(), db.stat().st_mtime_ns
    case = controller.get_validation_case("job-shared", 1, store_path=str(db))
    assert "PENDING" in case.activation_blocked_reason
    assert controller.list_open_validation_cases(store_path=str(db)) == []
    assert (db.read_bytes(), db.stat().st_mtime_ns) == before


def test_open_validation_cases_scan_beyond_first_500_runs(tmp_path: Path, monkeypatch) -> None:
    from unittest.mock import Mock

    import src.application.results_controller as owner

    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    _insert_same_job_runs(db, count=501)
    with sqlite3.connect(str(db)) as conn:
        conn.execute(
            """
            CREATE TABLE run_validations (
                validation_id INTEGER PRIMARY KEY,
                run_id INTEGER NOT NULL,
                operator_initials TEXT NOT NULL,
                validated_at_utc TEXT NOT NULL,
                comment TEXT NOT NULL DEFAULT '',
                supersedes_validation_id INTEGER,
                created_at_utc TEXT
            )
            """
        )
        conn.executemany(
            """
            INSERT INTO run_validations (
                validation_id, run_id, operator_initials, validated_at_utc, comment,
                supersedes_validation_id, created_at_utc
            ) VALUES (?, ?, 'AB', '2026-01-01T10:00:00Z', '', NULL, '2026-01-01T10:00:00Z')
            """,
            ((run_id, run_id) for run_id in range(2, 502)),
        )
        conn.commit()
    services = _configure_results_services(root, db)
    scan = Mock(wraps=owner.list_result_runs)
    validations = Mock(wraps=owner.list_run_validations_readonly)
    monkeypatch.setattr(owner, "list_result_runs", scan)
    monkeypatch.setattr(owner, "list_run_validations_readonly", validations)

    open_cases = services.results.list_open_validation_cases()
    assert [item.run_id for item in open_cases] == [1]
    assert scan.call_count == 1
    assert scan.call_args.kwargs == {"limit": None}
    assert [call.args[1] for call in validations.call_args_list] == [list(range(501, 1, -1)), [1]]
    assert [item.run_id for item in services.results.list_open_validation_cases(limit=1)] == [1]

    services.results.validate_report_run(open_cases[0].report_id, 1, "AB")
    corrupt = root / "storage" / "ingestion" / "corrupt.json"
    corrupt.parent.mkdir(parents=True, exist_ok=True)
    corrupt.write_text("{", encoding="utf-8")
    assert services.results.list_open_validation_cases() == []


def test_open_validation_paths_scan_once_and_preserve_order_and_queue_precedence(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    import src.application.results_controller as owner
    import src.ingestion.service as ingestion

    db = tmp_path / "runs.sqlite3"
    _insert_same_job_runs(db, count=4)
    with sqlite3.connect(db) as conn:
        conn.executemany("UPDATE runs SET job_id=?, pdf_path=? WHERE id=?", [
            (f"job-{i}", str(tmp_path / f"source-{i}.pdf"), i) for i in range(1, 5)
        ])
    services = _configure_results_services(tmp_path, db)
    job = lambda n, status: SimpleNamespace(job_id=f"job-{n}", status=status)
    queue = Mock(return_value=[job(2, "DONE"), job(2, "FAILED"), job(3, "FAILED"), job(3, "DONE")])
    ledger = Mock(wraps=ingestion.list_records)
    monkeypatch.setattr(owner, "list_jobs", queue)
    monkeypatch.setattr(ingestion, "list_records", ledger)

    result = services.results.list_open_validation_cases()
    assert [(item.run_id, item.current_pdf_path) for item in result] == [
        (i, str(tmp_path / f"source-{i}.pdf")) for i in (4, 1)
    ]
    queue.assert_called_once_with(str(tmp_path), create_missing=False)
    ledger.assert_called_once_with(tmp_path)

    queue.return_value = [job(2, "DONE"), job(3, "DONE"), job(4, "PENDING")]
    assert [item.run_id for item in services.results.list_open_validation_cases(limit=2)] == [3, 2]
    assert queue.call_count == ledger.call_count == 2


def test_report_lists_propagate_an_unreadable_import_ledger(tmp_path):
    from src.ingestion.store import IngestionStoreError

    db = tmp_path / "runs.sqlite3"
    _insert_same_job_runs(db, count=1)
    controller = _configure_results_services(tmp_path, db).results
    ledger = tmp_path / "storage" / "ingestion" / "corrupt.json"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text("{", encoding="utf-8")

    with pytest.raises(IngestionStoreError, match="corrupt_record"):
        controller.list_recent_reports()
    with pytest.raises(IngestionStoreError, match="corrupt_record"):
        controller.list_open_validation_cases()


def test_open_validation_cases_exclude_payload_rework_and_include_ambiguous(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    _create_runs_db(db)
    services = _configure_results_services(root, db)

    assert [item.run_id for item in services.results.list_open_validation_cases()] == [1]
    with sqlite3.connect(str(db)) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS run_validations (
                validation_id INTEGER PRIMARY KEY,
                run_id INTEGER NOT NULL,
                operator_initials TEXT NOT NULL,
                validated_at_utc TEXT NOT NULL,
                comment TEXT NOT NULL DEFAULT '',
                supersedes_validation_id INTEGER,
                created_at_utc TEXT
            )
            """
        )
        conn.executemany(
            """
            INSERT INTO run_validations (
                validation_id, run_id, operator_initials, validated_at_utc, comment,
                supersedes_validation_id, created_at_utc
            ) VALUES (?, 1, ?, '2026-01-01T10:00:00Z', '', NULL, '2026-01-01T10:00:00Z')
            """,
            ((1, "AB"), (2, "CD")),
        )
        conn.commit()

    ambiguous = services.results.list_open_validation_cases()
    assert len(ambiguous) == 1
    assert ambiguous[0].run_id == 1
    assert ambiguous[0].validation_ambiguous is True


def test_open_validation_cases_exclude_failed_processing(tmp_path: Path) -> None:
    from src.jobqueue.api import claim_next_job, enqueue_pdf_job, mark_job_failed

    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    pdf = root / "fail.pdf"
    pdf.write_bytes(b"fail")
    job = enqueue_pdf_job(str(root), str(pdf), source="test-app-manual")
    assert claim_next_job(str(root), "w-test") is not None
    mark_job_failed(str(root), job.job_id, worker_id="w-test", error="configured_fields_empty: note")
    _create_runs_db_with_pdf(db, str(pdf), job_id=job.job_id)
    services = _configure_results_services(root, db)

    assert services.results.list_open_validation_cases() == []


@pytest.mark.parametrize("queue_status", ["PENDING", "PROCESSING"])
def test_open_validation_cases_exclude_nonterminal_processing(
    tmp_path: Path, queue_status: str
) -> None:
    from src.jobqueue.api import claim_next_job, enqueue_pdf_job

    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    pdf = root / "partial.pdf"
    pdf.write_bytes(b"partial")
    job = enqueue_pdf_job(str(root), str(pdf), source="test-app-manual")
    if queue_status == "PROCESSING":
        assert claim_next_job(str(root), "w-test") is not None
    _create_runs_db_with_pdf(db, str(pdf), job_id=job.job_id)
    (root / "jobs" / f"{job.job_id}.json").write_text(
        json.dumps(
            {
                "job_id": job.job_id,
                "pdf_path": str(pdf),
                "status": "OUTPUT_PLANNED",
                "structured_status": "pending",
                "steps": [],
            }
        ),
        encoding="utf-8",
    )
    services = _configure_results_services(root, db)
    assert services.results.list_open_validation_cases() == []


def test_failed_processing_status_dominates_validation(tmp_path: Path) -> None:
    from src.jobqueue.api import claim_next_job, enqueue_pdf_job, mark_job_failed
    from src.application.api import ValidationConflictError
    from src.resultvalidation.api import validate_run

    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    pdf = root / "fail.pdf"
    pdf.write_bytes(b"fail")
    job = enqueue_pdf_job(str(root), str(pdf), source="test-app-manual")
    claimed = claim_next_job(str(root), "w-test")
    assert claimed is not None
    mark_job_failed(str(root), job.job_id, worker_id="w-test", error="validation_failed")
    _create_runs_db_with_pdf(db, str(pdf), job_id=job.job_id)
    services = _configure_results_services(root, db)
    report = services.results.list_recent_reports(limit=1)[0]
    # Retained legacy metadata can predate the current processing failure. New
    # validation through the application is now explicitly forbidden here.
    validate_run({"path": str(db)}, 1, "AB")
    with pytest.raises(ValidationConflictError, match="DONE"):
        services.results.validate_report_run(report.report_id, 1, "AB")
    refreshed = services.results.list_recent_reports(limit=1)[0]
    assert refreshed.display_status == "Verarbeitung fehlgeschlagen"
    assert refreshed.validation_status == "Validiert"
    assert refreshed.report_status == "Prüfung erforderlich"


def test_payload_parse_error_dominates_validation_status(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    _create_runs_db(db)
    services = _configure_results_services(root, db)
    reports = {item.job_id: item for item in services.results.list_recent_reports()}
    assert reports["job1"].report_status == "Unvalidiert"
    assert reports["job2"].report_status == "Prüfung erforderlich"
    assert reports["job2"].display_status == "Unbekannt"


def test_validate_does_not_cross_reports_or_overwrite(tmp_path: Path) -> None:
    from src.application.api import ValidationConflictError, ValidationInputError

    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    _create_runs_db(db)
    services = _configure_results_services(root, db)
    reports = {item.job_id: item for item in services.results.list_recent_reports()}

    with pytest.raises(ValidationInputError, match="run_not_in_report"):
        services.results.validate_report_run(reports["job1"].report_id, 2, "AB")
    with pytest.raises(ValidationInputError, match="operator_initials_required"):
        services.results.validate_report_run(reports["job1"].report_id, 1, "  ")

    services.results.validate_report_run(reports["job1"].report_id, 1, "AB", "erste")
    with pytest.raises(ValidationConflictError, match="validation_already_exists"):
        services.results.validate_report_run(reports["job1"].report_id, 1, "CD", "still")

    corrected = services.results.correct_report_run(reports["job1"].report_id, 1, "CD", "korrektur")
    assert corrected.supersedes_validation_id is not None
    detail = services.results.get_report_detail(reports["job1"].report_id)
    assert detail is not None
    occurrence = detail.assay_groups[0].occurrences[0]
    assert occurrence.current_validation is not None
    assert occurrence.current_validation.operator_initials == "CD"
    assert [item.operator_initials for item in occurrence.validation_history] == ["AB", "CD"]
    assert occurrence.validation_history[0].comment == "erste"


def test_validation_and_correction_persist_without_excel_or_job_plan_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib
    from openpyxl import Workbook

    root = tmp_path / "proj"
    root.mkdir()
    db = root / "runs.sqlite3"
    _create_runs_db(db)
    services = _configure_results_services(root, db)
    report = {item.job_id: item for item in services.results.list_recent_reports()}["job1"]
    workbook = root / "existing.xlsx"
    Workbook().save(workbook)
    plan = root / "jobs" / "job1.json"
    plan.parent.mkdir(exist_ok=True)
    plan.write_text(json.dumps({"status": "DONE", "output_plan": {"version": 2, "output_mode": "both"}}), encoding="utf-8")
    def snapshot(path):
        return hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns
    before = {path: snapshot(path) for path in (workbook, plan)}
    with sqlite3.connect(db) as conn:
        runs_before = conn.execute("SELECT * FROM runs ORDER BY id").fetchall()
    calls = []
    def forbidden(*_args, **_kwargs):
        calls.append("called")
        raise AssertionError("validation must not invoke any Excel release or writer")
    monkeypatch.setattr("src.jobcontroller.api.release_validated_run", forbidden)
    monkeypatch.setattr("src.jobcontroller.jobcontroller.JobController.release_validated_run", forbidden)
    monkeypatch.setattr("src.writer.api.write_record", forbidden)
    monkeypatch.setattr("src.writer.api.update_validation_metadata", forbidden)

    saved = services.results.validate_report_run(report.report_id, 1, "AB", "first")
    corrected = services.results.correct_report_run(report.report_id, 1, "CD", "correction")
    assert saved.operator_initials == "AB"
    assert corrected.operator_initials == "CD"
    assert corrected.supersedes_validation_id == saved.validation_id
    assert saved.excel_export_status == corrected.excel_export_status == "not_required"
    assert saved.excel_export_error == corrected.excel_export_error == ""
    assert services.results.list_open_validation_cases() == []
    restarted = _configure_results_services(root, db)
    detail = restarted.results.get_report_detail(report.report_id)
    occurrence = detail.assay_groups[0].occurrences[0]
    assert occurrence.current_validation.validation_id == corrected.validation_id
    assert [item.validation_id for item in occurrence.validation_history] == [saved.validation_id, corrected.validation_id]
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT * FROM runs ORDER BY id").fetchall() == runs_before
        assert conn.execute("SELECT COUNT(*) FROM run_validations WHERE run_id = 1").fetchone()[0] == 2
    assert {path: snapshot(path) for path in before} == before
    assert list(root.rglob("*.xlsx")) == [workbook]
    assert list(root.rglob("*.tmp")) == list(root.rglob("*.lock")) == []
    assert calls == []
