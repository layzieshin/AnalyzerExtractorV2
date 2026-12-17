"""Cross-key profile sharing, real measurement isolation and immutable closure history."""
import sqlite3
from types import SimpleNamespace

import pytest

from src.application.api import QualityControlApplicationError
from src.application.rules_controller import RuleSuiteController
from src.qualitycontrol.api import get_report_evidence
from test_application_qualitycontrol import services_for
from test_qualitycontrol_profiles_lots import fixture, add_run


def test_statistics_are_not_sd_references():
    from src.qualitycontrol.api import descriptive_statistics, suggest_controls
    def sample(*values):
        return descriptive_statistics([{"control_id":"a", "chart":{"points":[{"y":v} for v in values]}}])["a"]
    assert sample("8","10","12") == {"mean":"10","sample":"2","cv":"20"}
    assert sample("0") == {"mean":"0","sample":None,"cv":None}
    assert sample()["mean"] is None
    fields = ["PCQ1_IST", "PCQ1SOLL", "PCQ1_LOW", "PCQ1_HIGH", "NCQ1_IST", "S3_SOLL"]
    assert suggest_controls(fields)[0]["fields"] == dict(zip(["IST","SOLL","MIN","MAX"], fields))
    assert not suggest_controls(fields + ["PCQ1_MIN"])


def test_family_shares_only_the_profile(tmp_path, monkeypatch):
    spec, _ = fixture(tmp_path)
    services = services_for(tmp_path, spec)
    monkeypatch.setattr(RuleSuiteController, "list_inventory", lambda *a, **k: [
        SimpleNamespace(assay_name="Test", assay_key="A", manufacturer_keys=("A", "B"), valid=True)])
    with sqlite3.connect(spec["path"]) as conn:
        conn.execute("UPDATE runs SET assay_key='B' WHERE id=2")
    first, second = services.results.list_qc_lots()
    assert first.profile_version_id == second.profile_version_id == 1
    assert first.lot_key != second.lot_key
    detail = services.results.get_qc_lot_detail(second)
    assert detail.source_manifest["assay_key"] == "B"
    assert [r["run_id"] for r in detail.source_manifest["population"]] == [2]
    services.results.save_qc_lot(detail, {}, operator_initials="RK", request_id="save")
    assert services.results.list_qc_lots()[1].state == "open"


def test_manual_closure_and_addendum(tmp_path):
    spec, _ = fixture(tmp_path)
    results = services_for(tmp_path, spec).results
    def load():
        return results.get_qc_lot_detail(results.list_qc_lots()[0])
    results.save_qc_lot(load(), {}, operator_initials="RK", request_id="save")
    detail = load()
    closed = results.close_qc_lot(detail, results.get_qc_analysis(detail), operator_initials="RK", request_id="c")
    assert closed["snapshot"]["closure_mode"] == "manual"
    frozen = get_report_evidence(spec, lot_version_id=closed["version_id"])
    assert load().case.additions == 0
    add_run(spec, 3, validated=False)
    assert load().case.additions == 1
    results.reopen_qc_lot(load(), reason="Nachtrag", operator_initials="RK", request_id="r")
    detail = load()
    assert detail.case.pending == 1
    with pytest.raises(QualityControlApplicationError, match="gesperrt"):
        results.close_qc_lot(detail, results.get_qc_analysis(detail), operator_initials="RK", request_id="c2")
    assert get_report_evidence(spec, lot_version_id=closed["version_id"]) == frozen
