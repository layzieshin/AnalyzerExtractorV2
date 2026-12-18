from dataclasses import replace
import json
import sqlite3

import pytest

from src.application.api import AutomaticRule, DesktopSettings, create_desktop_services
from src.resultvalidation.api import list_run_validations_readonly
from test_jobcontroller_reanalysis import _rule


def fixture(root, *, enabled=True, statuses=("Validationskriterien erfüllt",), watch=False,
            field="VALIDATION", expected="Validationskriterien erfüllt", registered=True):
    import fitz
    (root/"rules").mkdir()
    (root/"inbox").mkdir()
    (root/"archive").mkdir()
    pdf = root/"inbox"/"plate.pdf"
    assays = []
    with fitz.open() as doc:
        for i, status in enumerate(statuses):
            key, name = f"({1111+i})", f"Assay {chr(65+i)}"
            rule = _rule(key, name)
            rule["extract_rules"]["fields"].append({"key":"VALIDATION","regex":r"Status: ([^\n]+)"})
            (root/"rules"/f"{i}.json").write_text(json.dumps(rule),encoding="utf-8")
            assays.append({"assay_key":key,"ruleset_file":f"{i}.json"})
            page = doc.new_page()
            page.insert_text((40, 40), "\n".join([name, key, "OldLot: L1", "OldPlate: P1",
                "Date: 2026-11-11", "Time: 08:12:00", f"Test: T{i}", "OldValue: 0", "Status: "+status]), fontsize=9)
        doc.save(pdf)
    (root/"rules"/"index.json").write_text(json.dumps({"assays":assays}),encoding="utf-8")
    services = create_desktop_services(root)
    config = DesktopSettings("sqlite",str(root/"ledger.sqlite"),device_id="dev" if registered else None,
        watch_enabled=watch,watch_input_path=str(root/"inbox"),watch_backup_path=str(root/"archive"),
        operator_initials="OLD")
    services.settings.save(config, automatic_rule=AutomaticRule(enabled,field,expected))
    if registered:
        state = services.settings.get_qc_configuration()
        services.settings.save_qc_inventory(state, {"default_device_id":"dev","devices":[
            {"device_id":"dev","display_name":"Beispiel", "serial_number":"SN1"}]}, "QA", "new")
    return services, pdf


def test_fresh_mixed_report_only_eligible_measurement(tmp_path):
    services, pdf = fixture(tmp_path, statuses=("Validationskriterien erfüllt","Validationskriterien erfüllt"),
                            field="TEST",expected="T0")
    result, = services.import_for_session("RR",active=lambda:True,paths=[str(pdf)])
    assert result["status"] == "DONE", (result,services.extraction.list_processing_items())
    assert result["automatic"] == 1, (result,services.extraction.list_import_records())
    case, = services.results.list_open_validation_cases()
    assert case.assay_name == "Assay B"
    spec = {"driver":"sqlite","path":services.settings.load().sqlite_path}
    record, = list_run_validations_readonly(spec,[1,2]).records
    assert record.operator_initials == "RR" and record.comment == "Automatisch validiert"
    assert json.loads(record.automatic_rule)["actual"] == "T0"
    item=services.results.get_validation_case(case.report_id,1,store_path=spec["path"])
    assert item.current_validation.automatic_rule["field"] == "TEST"
    assert services.results.reanalyze_selected_cases([item],"RR",request_id="retry").items[0].error
    assert not services.import_for_session("XX",active=lambda:True,paths=[str(pdf)])[0]["automatic"]


@pytest.mark.parametrize("options",[{"enabled":False},{"registered":False},{"expected":"validationskriterien erfüllt"},
                                    {"expected":"Validationskriterien erfüllt "},{"field":"missing"},
                                    {"statuses":("anderer Status",)}])
def test_fail_closed(tmp_path,options):
    services, pdf = fixture(tmp_path,**options)
    item, = services.import_for_session("RR",active=lambda:True,paths=[str(pdf)])
    assert item["status"]=="DONE" and not item["automatic"]
    assert len(services.results.list_open_validation_cases())==1


def test_no_session_no_catchup_and_settings_persist(tmp_path):
    services,pdf=fixture(tmp_path,enabled=False)
    assert not services.import_for_session("",active=lambda:True,paths=[str(pdf)])
    assert not services.import_for_session("RR",active=lambda:False,paths=[str(pdf)])
    services.extraction.enqueue_manual_pdfs([str(pdf)])
    services.settings.save(services.settings.load(),automatic_rule=AutomaticRule(True))
    services=create_desktop_services(tmp_path)
    assert services.settings.automatic_rule().enabled
    services.settings.save(services.settings.load())
    assert services.settings.automatic_rule().enabled
    assert not services.import_for_session("RR",active=lambda:True,paths=[str(pdf)])[0]["automatic"]
    assert services.extraction.process_next().queue_status=="DONE"
    assert len(services.results.list_open_validation_cases())==1


@pytest.mark.parametrize("negative", ["nicht erfüllt", "nicht erfuellt"])
@pytest.mark.parametrize("reverse", [True, False])
def test_rejected_device_assay_is_independent(tmp_path, negative, reverse):
    statuses = ["Validationskriterien erfüllt", "Validationskriterien " + negative]
    services, pdf = fixture(tmp_path, statuses=statuses[::-1] if reverse else statuses)
    result, = services.import_for_session("RR",active=lambda:True,paths=[str(pdf)])
    assert result["status"] == "DONE" and result["automatic"] == 1
    case, = services.results.list_open_validation_cases()
    assert case.analyzer_status == "failed"
    assert case.assay_name == ("Assay A" if reverse else "Assay B")


def test_watch_uses_current_session(tmp_path,monkeypatch):
    services,pdf=fixture(tmp_path,watch=True)
    original=services.extraction.run_watch_cycle
    monkeypatch.setattr(services.extraction,"run_watch_cycle",lambda:original(stable_window_s=0))
    items=services.import_for_session("WX",active=lambda:True)
    items+=services.import_for_session("WX",active=lambda:True)
    assert sum(it["automatic"] for it in items)==1, (items,services.extraction.list_processing_items())
    assert not services.results.list_open_validation_cases()


@pytest.mark.parametrize("cause",["signout","changed_rule","missing","duplicate","identity","revision","different_pdf"])
def test_changes_during_import_block_automation(tmp_path,monkeypatch,cause):
    from types import SimpleNamespace
    services,pdf=fixture(tmp_path)
    original=services.extraction.process_registered
    alive=True

    def process(record,settings):
        nonlocal alive
        outcome=original(record,settings)
        if cause=="signout":
            alive=False
        elif cause=="different_pdf":
            from webview_fixture import report
            report(pdf, "Assay A", "(1111)", "CHANGED", "12:45:00", "NEW")
        elif cause=="changed_rule":
            services.settings.save(settings,automatic_rule=AutomaticRule(False))
        elif cause=="identity":
            source=SimpleNamespace(job_id=record.processing_job_id,done=False)
            monkeypatch.setattr(services.rules,"list_identity_case_items",lambda **kw:[SimpleNamespace(sources=[source])])
        elif cause=="revision":
            cases=services.results.list_open_validation_cases()
            assert services.results.reanalyze_selected_cases(cases,"XY",request_id="manual").items[0].revision_id
        elif cause=="duplicate":
            with sqlite3.connect(settings.sqlite_path) as connection:
                connection.execute("""INSERT INTO duplicate_candidates(status,existing_run_id,assay_key,dedupe_key,
                    candidate_payload_json,candidate_meta_json,detected_at)
                    VALUES('pending',1,'(1111)','a','{}','{}','2026-01-01')""")
        else:
            import src.resultvalidation.store as store
            read=store.get_result_run
            def partial(*args):
                row=read(*args)
                row["payload"]["value"]=""
                return row
            monkeypatch.setattr(store,"get_result_run",partial)
        return outcome

    monkeypatch.setattr(services.extraction,"process_registered",process)
    item,=services.import_for_session("RR",active=lambda:alive,paths=[str(pdf)])
    assert item["status"]=="DONE" and not item["automatic"]
    assert len(services.results.list_open_validation_cases())==1


def test_first_start_and_audit_survive_disable(tmp_path):
    assert create_desktop_services(tmp_path).settings.automatic_rule()==AutomaticRule(False)
    services,pdf=fixture(tmp_path,field="value",expected="0")
    item,=services.import_for_session("RR",active=lambda:True,paths=[str(pdf)])
    assert item["automatic"]==1
    services.settings.save(services.settings.load(),automatic_rule=AutomaticRule(False))
    reloaded=create_desktop_services(tmp_path)
    assert not reloaded.settings.automatic_rule().enabled
    report,=reloaded.results.list_recent_reports()
    run=reloaded.results.get_report_detail(report.report_id).assay_groups[0].occurrences[0]
    assert run.current_validation.automatic_rule["expected"]=="0"
    assert run.current_validation.operator_initials=="RR"


def test_prior_failed_direct_submission_is_not_fresh(tmp_path):
    import hashlib
    services,pdf=fixture(tmp_path)
    job=hashlib.sha256(pdf.read_bytes()).hexdigest()[:16]
    (tmp_path/"jobs").mkdir(exist_ok=True)
    (tmp_path/"jobs"/f"{job}.json").write_text(json.dumps({"job_id":job,"status":"FAILED","steps":[]}))
    item,=services.import_for_session("RR",active=lambda:True,paths=[str(pdf)])
    assert item["status"]=="DONE" and not item["automatic"]
    assert len(services.results.list_open_validation_cases())==1


def test_conflicting_second_status_not_auto(tmp_path):
    services,pdf=fixture(tmp_path,statuses=("Validationskriterien erfüllt\nValidationskriterien nicht erfuellt",))
    item,=services.import_for_session("RR",active=lambda:True,paths=[str(pdf)])
    assert item["status"]=="DONE" and not item["automatic"]
    assert len(services.results.list_open_validation_cases())==1


def test_replayed_automatic_evidence_not_accepted(tmp_path):
    import hashlib
    from src.resultvalidation.api import validate_import, ValidationStateConflictError
    services,pdf=fixture(tmp_path,enabled=False)
    sha=hashlib.sha256(pdf.read_bytes()).hexdigest()
    services.import_for_session("RR",active=lambda:True,paths=[str(pdf)])
    spec={"driver":"sqlite","path":services.settings.load().sqlite_path}
    rule=dict(field="VALIDATION",expected="Validationskriterien erfüllt",device="dev",path=str(pdf),
              job_id=sha[:16],sha256=sha,source="manual")
    for data in ({"x":1},rule):
        with pytest.raises(ValidationStateConflictError):
            validate_import(spec,1,"FAKE",request_id="bad",project_root=str(tmp_path),rule=data,
                            check_current=lambda _:True)
    assert len(services.results.list_open_validation_cases())==1
