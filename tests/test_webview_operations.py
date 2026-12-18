import hashlib

import pytest

from interfaces.webview.desktop import RequestError, Session
from src.application.api import DesktopSettings, create_desktop_services
from test_monthly_archive_integration import _flow
from test_qualitycontrol_profiles_lots import fixture, add_run, payload
from test_application_qualitycontrol import services_for


def client(s):
    app = Session(s.results, services=s)
    token = app.request("login", "", {"initials":"XY"})["token"]
    return lambda action, selection=(), **kw: app.request(action, token, kw, selection)


def test_diagnostics_retry_leaves_other_jobs_pending(tmp_path):
    from webview_fixture import report, prepare
    prepare(tmp_path, desktop=True)
    s = create_desktop_services(tmp_path)
    for i in [1,2]:
        path = tmp_path / f"Unknown{i}.pdf"
        report(path,"Unknown","(9876)",f"Plate{i}","11:23:59","E260827CC")
        s.extraction.enqueue_manual_pdfs([str(path)])
        if i==1:
            assert s.extraction.process_next().queue_status=="FAILED"
    call=client(s)
    row, = call("diagnoses")
    info=call("diagnosis",id=row["id"])
    assert info["retry"] and info["candidates"][0]["name"]=="Unknown"
    with pytest.raises(RequestError):
        call("diagnosisRetry",id=row["id"])
    result=call("diagnosisRetry",id=row["id"],confirm=True)
    assert result["status"]=="FAILED"
    assert any(j.file_name=="Unknown2.pdf" and j.status=="PENDING" for j in s.extraction.list_processing_items())


def test_statistics_evidence_and_selected_versions(tmp_path):
    from test_qualitycontrol_profiles_lots import save_profile,context,profile_payload
    spec,original = fixture(tmp_path)
    profile=profile_payload()
    profile["controls"][0]["sd_reference"]={"kind":"manual","value":"1.5"}
    v=save_profile(spec,profile,expected_version_id=original["version_id"],expected_inventory_version_id=1,
                   context=context("manual"))
    add_run(spec, 10, lot="L2", data=payload("2026-03-01"))
    call = client(services_for(tmp_path, spec))
    row = call("qcList")[0]
    detail = call("qcShow", id=row["id"])
    assert detail["defaults"]=={"c1":"1.5"}
    assert len(detail["series"][0]["chart"]["points"]) == 2
    lots = call("qcSave", ticket=detail["ticket"], confirm=True,
                choices={"c1":{"mode":"manual","value":"1"}})
    with pytest.raises(RequestError):
        call("qcSave", ticket=detail["ticket"], confirm=True, choices={})
    row = next(r for r in lots if r["selected"])
    view = call("qcShow", id=row["id"])
    assert view["refs"] == {"c1":"manual"}
    check = dict(ticket=view["ticket"])
    with pytest.raises(RequestError):
        call("qcClose", **check)
    page = call("qcPreview", **check)
    assert page["src"].startswith("data:image/png;base64,") and page["count"] > 0
    assert page["number"] == 0
    alternative = call("qcPreview", **check, printCopy=True, manufacturer=False)
    assert alternative["sha256"] != page["sha256"]
    assert call("qcPreview", **check)["sha256"] == page["sha256"]
    closed = call("qcClose", confirm=True, **check)
    view = call("qcShow", id=closed[0]["id"])
    assert call("qcPreview", ticket=view["ticket"])["sha256"] == page["sha256"] == view["versions"][0]["hash"]
    with pytest.raises(RequestError):
        call("qcPreview", **check)
    file = tmp_path / "report.pdf"
    assert call("qcExport", ticket=view["ticket"], selection=[str(file)]) == file.name
    assert hashlib.sha256(file.read_bytes()).hexdigest() == view["versions"][0]["hash"]
    copy_file = tmp_path / "copy.pdf"
    assert call("qcExport", ticket=view["ticket"], selection=[str(copy_file)], printCopy=True,
                manufacturer=False, sd=True) == copy_file.name
    assert copy_file.read_bytes() != file.read_bytes()
    assert view["series"][0]["chart"]["limits"] == {"state":"uniform", "min":"30", "max":"50"}
    current = call("qcReopen", ticket=view["ticket"], reason="QA", confirm=True)
    profile["name"]="Different"
    new=save_profile(spec,profile,expected_version_id=v["version_id"],expected_inventory_version_id=1,
                     context=context("edit"))
    old = call("qcShow", id=call("qcList")[0]["id"], version=view["evidence"], profile=new["version_id"])
    assert old["profile"]==v["version_id"]
    with pytest.raises(RequestError):
        call("qcSave", ticket=old["ticket"], confirm=True, choices={})


def test_qc_preview_does_not_close_or_survive_changed_sources(tmp_path):
    from src.application.api import QualityControlApplicationError
    from test_application_qualitycontrol import _open_controller_lot
    spec, _ = fixture(tmp_path)
    services = services_for(tmp_path, spec)
    detail = _open_controller_lot(services)
    result = services.results
    analysis = result.get_qc_analysis(detail)
    class Scope:
        pass
    scope = Scope()
    page, digest = result.preview_qc_report(detail, analysis, scope=scope)
    assert page.page_count >= 1 and len(digest) == 64
    assert not result.list_qc_report_versions(detail.case)
    add_run(spec, 3, data=payload("2026-01-03"))
    with pytest.raises(QualityControlApplicationError, match="geändert|veraltet"):
        result.close_qc_lot(detail, analysis, preview_scope=scope, operator_initials="QA", request_id="stale")
    with pytest.raises(QualityControlApplicationError, match="geändert|veraltet"):
        result.preview_qc_report(detail, analysis, scope=scope)
    assert not result.list_qc_report_versions(detail.case)


def test_archive_exact_selected_plate_and_confirmation(tmp_path):
    incoming, store, _, paths, res = _flow(tmp_path)
    services = create_desktop_services(tmp_path)
    services.settings.save(DesktopSettings("sqlite", str(store), watch_input_path=str(incoming), archive_mode="monthly"))
    call = client(services)
    cutoff = "2026-11-25"
    plan = call("archivePreview", cutoff=cutoff, ticket=call("archiveStart")["ticket"])
    group, = plan["groups"]
    assert group["eligible"] and len(group["files"]) == 4
    pdf=next(f for f in group["files"] if f["kind"]=="pdf")
    assert not pdf["canOmit"]
    with pytest.raises(RequestError):
        call("archiveExcept",ticket=plan["ticket"],cutoff=cutoff,pdf=pdf["id"],confirm=True)
    args = dict(ticket=plan["ticket"], selected=[group["id"]], cutoff=cutoff)
    with pytest.raises(RequestError):
        call("archiveCommit", **args)
    assert res.exists() and all(p.exists() for p in paths)
    assert call("archiveCommit", **args, confirm=True) == 1
    assert (incoming/"2026/11_November/res"/res.name).exists()
    with pytest.raises(RequestError):
        call("archiveCommit", **args, confirm=True)
