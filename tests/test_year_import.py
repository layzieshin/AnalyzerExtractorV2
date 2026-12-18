from dataclasses import replace
from datetime import date
from pathlib import Path
import shutil

import pytest

from src.application.api import SettingsValidationError
from src.ingestion.api import inspect_year
from test_session_import import fixture


def year_data(tmp_path):
    services, pdf = fixture(tmp_path)
    root = tmp_path / "2024"
    month = root / "04_ April"
    (month / "res").mkdir(parents=True)
    target = month / "a.pdf"
    shutil.copyfile(pdf, target)
    services.settings.save(replace(services.settings.load(), year_path=str(root)))
    return services, target


def test_read_only_months_and_exceptions(tmp_path):
    s, pdf = year_data(tmp_path)
    month = pdf.parent
    (month / "empty.PDF").touch()
    (month / "res" / "test.RES").touch()
    shutil.copyfile(pdf, month / "res" / pdf.name)
    (month.parent / "05_Mai").mkdir()
    shutil.copyfile(pdf, month.parent / "05_Mai" / "current.pdf")
    files, problems = inspect_year(month.parent, today=date(2024, 5, 1))
    assert not problems and len(files) == 4
    assert [f.path for f in files if f.selected] == [pdf]
    assert sum(bool(f.problem) for f in files) == 1
    assert sum(f.in_res for f in files) == 1
    assert not s.extraction.list_import_records()
    (month.parent / "04_April").mkdir()
    files, problems = inspect_year(month.parent)
    assert problems and all(f.month != 4 for f in files)


def test_year_rejects_pending_immediate_archive_even_after_watch_changed(tmp_path):
    services, pdf = fixture(tmp_path)
    root = tmp_path / "2024"
    folder = root / "04_ April"
    folder.mkdir(parents=True)
    target = folder / "test.pdf"
    shutil.copyfile(pdf, target)
    settings = services.settings.load()
    services.settings.save(replace(settings, watch_enabled=True, watch_input_path=str(folder)))
    services.extraction.run_watch_cycle(stable_window_s=0)
    assert services.extraction.list_import_records()
    with pytest.raises(SettingsValidationError, match="Sofortablage"):
        services.settings.save(replace(settings, year_path=str(root)))
    assert not services.settings.load().year_path
    assert target.read_bytes() == pdf.read_bytes()


def test_explicit_rescan_verifies_same_time_same_length_file(tmp_path):
    import os
    services, pdf = year_data(tmp_path)
    plan = services.year_proposal()
    assert plan.process(plan.rows[0]["key"], "QA", automatic=False, active=lambda: True)["status"] == "DONE"
    before = pdf.stat()
    contents = pdf.read_bytes()
    pdf.write_bytes(contents[:-1] + bytes([contents[-1] ^ 1]))
    os.utime(pdf, ns=(before.st_atime_ns, before.st_mtime_ns))
    row, = services.year_proposal(verify_files=True).rows
    assert row["state"] == "problem" and "Inhalt geändert" in row["note"]
    assert not row["selectable"]


def test_scanner_cannot_overlap_recursive_watch(tmp_path):
    s, pdf = year_data(tmp_path)
    with pytest.raises(SettingsValidationError):
        s.settings.save(replace(s.settings.load(), watch_enabled=True, watch_recursive=True,
                                watch_input_path=str(pdf.parent.parent), watch_backup_path=str(tmp_path/"backup")))


@pytest.mark.parametrize("auto", [False, True])
def test_year_select_and_repeat(tmp_path, auto):
    services, pdf = year_data(tmp_path)
    original = pdf.read_bytes()
    batch = services.year_proposal()
    row, = batch.rows
    assert row["selected"] and row["state"] == "new"
    result = batch.process(row["key"], "QA", automatic=auto, active=lambda: True)
    assert result["status"] == "DONE" and result["automatic"] == int(auto)
    assert pdf.read_bytes() == original
    assert len(services.results.list_open_validation_cases()) == int(not auto)
    known, = services.year_proposal().rows
    assert known["state"] == "known" and not known["selected"]
    assert len(services.extraction.list_import_records()) == 1
    sibling = pdf.with_name("nachtrag.pdf")
    shutil.copyfile(pdf, sibling)
    new = services.year_proposal()
    later, = [r for r in new.rows if r["selected"]]
    result = new.process(later["key"], "QA", automatic=auto, active=lambda: True)
    assert result["automatic"] == 0 and result["status"] == "skipped"
    assert len(services.extraction.list_import_records()) == 1


def test_year_submission_pins_default_device_and_content(tmp_path, monkeypatch):
    from src.jobcontroller.api import submit
    services, pdf = year_data(tmp_path)
    services.settings.save(replace(services.settings.load(), device_id=None))
    submitted = []

    def recording_submit(*args, **kwargs):
        submitted.append((kwargs["device_id"], kwargs["expected_sha256"]))
        return submit(*args, **kwargs)

    monkeypatch.setattr(services.extraction, "_submit_func", recording_submit)
    batch = services.year_proposal()
    result = batch.process(batch.rows[0]["key"], "QA", automatic=False, active=lambda: True)
    assert result["status"] == "DONE"
    assert submitted == [("dev", services.extraction.list_import_records()[0].content_sha256)]


def test_failed_year_retry_is_bound_to_original_context(tmp_path):
    services, pdf = year_data(tmp_path)
    settings = services.settings.load()
    rule = tmp_path / "rules/0.json"
    original = rule.read_bytes()
    rule.write_bytes(original.replace(b"OldValue:", b"BadValue:"))
    proposal = services.year_proposal()
    outcome = proposal.process(proposal.rows[0]["key"], "QA", automatic=False, active=lambda: True)
    assert outcome["status"] == "FAILED"
    rule.write_bytes(original)
    foreign = replace(settings, sqlite_path=str(tmp_path / "other.sqlite"))
    services.settings.save(foreign)
    item, = services.extraction.list_job_diagnoses()
    refused = services.extraction.retry_diagnosis(item, foreign)
    assert not refused.processed and "Jahresimport" in refused.message
    assert not Path(foreign.sqlite_path).exists()
    services.settings.save(settings)
    item, = services.extraction.list_job_diagnoses()
    assert services.extraction.retry_diagnosis(item, settings).queue_status == "DONE"


def test_year_rejects_changed_and_stale_selection(tmp_path):
    s, pdf = year_data(tmp_path)
    proposal = s.year_proposal()
    key = proposal.rows[0]["key"]
    with pytest.raises(ValueError):
        proposal.process("bogus", "QA", active=lambda: True, automatic=False)
    pdf.write_bytes(b"partial")
    with pytest.raises((ValueError, RuntimeError)):
        proposal.process(key, "QA", active=lambda: True, automatic=True)
    assert not s.extraction.list_import_records()


def test_interrupted_selection_persists_not_consent(tmp_path):
    services, pdf = year_data(tmp_path)
    for name in ("b.pdf", "c.pdf"):
        shutil.copyfile(pdf, pdf.with_name(name))
    first = services.year_proposal()
    assert first.restore("QA") == 0
    a, b, c = first.rows
    first.begin([a["key"], b["key"]], True)
    first.process_selected(a["key"], "QA", automatic=True, active=lambda: True)
    next_batch = services.year_proposal()
    assert next_batch.restore("QA") == 2 and next_batch.automatic is None
    assert [r["file"] for r in next_batch.rows if r["selected"]] == ["b.pdf"]
    assert services.year_proposal().restore("XX") == 0


def test_year_never_auto_validates_resumed_job(tmp_path):
    s, pdf = year_data(tmp_path)
    s.extraction.enqueue_manual_pdfs([str(pdf)], year_source=s.year_proposal().source)
    proposal = s.year_proposal()
    item, = proposal.rows
    assert item["state"] == "resume"
    result = proposal.process(item["key"], "QA", active=lambda: True, automatic=True)
    assert result["status"] == "DONE" and result["automatic"] == 0
    assert len(s.results.list_open_validation_cases()) == 1
