"""One acknowledgement is not a positive validation, even after restart."""
import pytest

from src.application.api import create_desktop_services, ValidationConflictError
from src.qualitycontrol.api import eligible_for_statistics, import_decisions
from src.resultstore.api import get_result_run
from src.resultvalidation.api import list_run_validations_readonly, validate_run, ValidationStateConflictError
from test_session_import import fixture
from test_monthly_archive_integration import _flow


@pytest.mark.parametrize("negative", [True, False])
def test_seen_bound_to_source_not_released(tmp_path, negative):
    services, pdf = fixture(tmp_path, enabled=False, statuses=(
        "Validationskriterien nicht erfüllt" if negative else "Validationskriterien erfüllt",))
    services.import_for_session("MK", active=lambda: True, paths=[str(pdf)])
    case, = services.results.list_open_validation_cases()
    spec = {"driver": "sqlite", "path": case.store_path}
    if negative:
        with pytest.raises(ValidationStateConflictError):
            validate_run(spec, case.run_id, "MK")
    else:
        with pytest.raises(ValidationConflictError):
            services.results.validate_report_run(case.report_id, case.run_id, "MK", failure_reason=" ",
                expected_selection_token=case.selection_token, store_path=case.store_path, request_id="empty")
    services.results.validate_report_run(case.report_id, case.run_id, "MK", failure_reason="" if negative else "Pipettierung",
        expected_selection_token=case.selection_token, store_path=case.store_path, request_id="seen")
    results = create_desktop_services(tmp_path).results
    assert not results.list_open_validation_cases()
    assert not list_run_validations_readonly(spec, [case.run_id]).records
    row = get_result_run(spec, case.run_id)
    assert not eligible_for_statistics(row)
    assert row["failure_review"]["origin"] == ("device" if negative else "manual")
    assert row["failure_review"]["initials"] == "MK"
    with pytest.raises(ValidationStateConflictError):
        validate_run(spec, case.run_id, "MK")


def test_seen_unlocks_only_one_result_of_plate(tmp_path):
    _, store, results, _, _ = _flow(tmp_path, validate=False, failed=True)
    cases = sorted(results.list_open_validation_cases(), key=lambda c: c.analyzer_status == "failed")
    assert cases[-1].analyzer_status == "failed"
    for case in cases:
        assert not results.preview_monthly_archive(cutoff="2026-11-25").groups[0].eligible
        results.validate_report_run(case.report_id, case.run_id, "MK", expected_selection_token=case.selection_token,
            store_path=str(store), request_id=f"seen-{case.run_id}", failure_reason="" if case is cases[-1] else None)
    assert results.preview_monthly_archive(cutoff="2026-11-25").groups[0].eligible


def test_ena_profile_defaults_by_test_not_report_id(tmp_path):
    services, pdf = fixture(tmp_path)
    spec = {"driver": "sqlite", "path": services.settings.load().sqlite_path}
    decisions = import_decisions(spec, {"(0753)": "(0753)", "(2d71)": "(0753)", "(8750)": "(8750)"}, "dev")
    assert {key: value["mode"] for key, value in decisions.items()} == {"(0753)": "extract", "(2d71)": "extract"}


def test_manual_failure_does_not_contribute_to_either_control_and_closure(tmp_path):
    from webview_fixture import prepare, operations
    prepare(tmp_path, desktop=True)
    operations(tmp_path)
    results = create_desktop_services(tmp_path).results
    def detail():
        return results.get_qc_lot_detail(next(c for c in results.list_qc_lots() if c.kit_lot == "E260827CC"))
    before = detail()
    assert before.source_manifest["excluded_count"] == 2
    case, = [c for c in results.list_open_validation_cases() if c.assay_key == "(9000)"]
    results.validate_report_run(case.report_id, case.run_id, "MK", expected_selection_token=case.selection_token,
        store_path=case.store_path, request_id="seen", failure_reason="Laborversuch")
    current = detail()
    assert current.source_manifest["excluded_count"] == 0
    assert current.source_manifest["included"] == before.source_manifest["included"]
    assert current.source_manifest["population_count"] == 10
    analysis = results.get_qc_analysis(current)
    assert all(p["run_id"] != case.run_id for p in current.source_manifest["population"])
    results.close_qc_lot(current, analysis, operator_initials="MK", request_id="close")
    assert detail().case.state == "closed"


def test_ena_alias_alongside_mpo_keeps_all_header_fields(tmp_path):
    import shutil
    import fitz
    from pathlib import Path
    from webview_fixture import report
    from src.application.api import DesktopSettings

    shutil.copytree(Path(__file__).resolve().parents[1] / "rules", tmp_path/"rules")
    services = create_desktop_services(tmp_path)
    services.settings.save(DesktopSettings("sqlite", str(tmp_path/"db.sqlite"), device_id="dev"))
    pdf = tmp_path/"combined.pdf"
    with fitz.open() as out:
        for i, (name, key) in enumerate([("Anti-ENA ProfilePlus 1 IgG","(2d71)"), ("Anti-MPO IgG","(3c84)")]):
            part = tmp_path/f"part{i}.pdf"
            report(part,name,key,"20261216_DEMO","14:15:01","E260827CC")
            with fitz.open(part) as src:
                out.insert_pdf(src)
        out.save(pdf)
    result, = services.import_for_session("QA", active=lambda: True, paths=[str(pdf)])
    assert result["status"] == "DONE", result
    ena, mpo = sorted(services.results.list_open_validation_cases(),key=lambda c:c.assay_key)
    assert len(ena.fields) == 8 and not ena.missing_fields
    spec = {"driver": "sqlite", "path": ena.store_path}
    assert not eligible_for_statistics(get_result_run(spec, ena.run_id))
    assert eligible_for_statistics(get_result_run(spec, mpo.run_id))
    services.results.validate_report_run(ena.report_id, ena.run_id, "MK", expected_selection_token=ena.selection_token,
                                         store_path=ena.store_path, request_id="ena")
    assert [c.run_id for c in services.results.list_open_validation_cases()] == [mpo.run_id]


@pytest.mark.parametrize("negative", [True, False])
@pytest.mark.parametrize("pattern", ["absent (.+)", "Validationskriterien()"])
def test_gaps_accepted_for_device_failure_only(tmp_path, negative, pattern):
    import json
    from test_webview_stage3 import session
    status = "Validationskriterien nicht erfüllt" if negative else "Validationskriterien erfüllt"
    services, pdf = fixture(tmp_path, statuses=(status,))
    path = tmp_path / "rules/0.json"
    rule = json.loads(path.read_text(encoding="utf-8"))
    rule["extract_rules"]["fields"].append({"key":"PCQ1_IST","regex":pattern})
    path.write_text(json.dumps(rule), encoding="utf-8")
    app, call = session(services)
    result, = call("import", {}, [str(pdf)])
    assert result["automatic"] == 0
    if not negative:
        assert result["status"] == "FAILED"
        return
    assert result["status"] == "DONE"
    entry, = call("queue")
    item = call("open", {"id":entry["id"]})
    assert not item["incomplete"] and item["analyzer"] == "failed"
    assert any(r["key"]=="PCQ1_IST" and not r["value"] for r in item["rows"])
    assert call("confirm", {"ticket":item["ticket"],"keys":[r["key"] for r in item["rows"]],
                            "failureReason":"","final":True})["saved"]
    assert not call("queue")
    spec = {"driver": "sqlite", "path": services.settings.load().sqlite_path}
    assert not eligible_for_statistics(get_result_run(spec, 1))
    assert not list_run_validations_readonly(spec, [1]).records
