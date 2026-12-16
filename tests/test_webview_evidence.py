from dataclasses import replace
import pytest

from src.application.api import DesktopSettings, ResultsController, PdfPreviewError, ValidationConflictError
from src.extractor.api import capture_spans
from test_jobcontroller_reanalysis import _prepare


def test_repeated_values_with_offsets():
    text = "value: 0\nmarker\nvalue: 0\nvalue: 0"
    rules = {"fields": [
        {"key": "x", "regex": r"value:( +0)", "search_from": {"after": "marker"}},
        {"key": "y", "regex": r"value: (0)", "search_from": {"line": 3}},
        {"key": "z", "regex": r"value: (0)"}]}
    assert capture_spans(text, rules, {"x": "0", "y": "0", "z": "1"}) == {
        "x": (23, 24), "y": (32, 33)}


def test_only_frozen_second_assay_highlighted(tmp_path):
    root, pdf, db, _, runs = _prepare(tmp_path, multiple=True)
    controller = ResultsController(root, settings_provider=lambda: DesktopSettings("sqlite", str(db)))
    case = next(c for c in controller.list_open_validation_cases() if c.run_id == runs[1])
    (root / "rules" / "b.json").write_text("{}", encoding="utf-8")
    page = controller.render_validation_page(case, 0, evidence=True)
    assert page.review and "old1" not in page.review["text"]
    assert len(page.review["hits"]) == 5
    hit = page.review["hits"]["DATUM"][0]
    assert page.review["text"][hit["start"]:hit["end"]] == "2026-11-11"
    assert hit["y"] > 0.21
    with pytest.raises(ValidationConflictError):
        controller.render_validation_page(replace(case, selection_token="stale"), 0)
    pdf.write_bytes(b"changed")
    with pytest.raises(PdfPreviewError):
        controller.render_validation_page(case, 0, evidence=True)


def test_missing_rule_proof_never_guesses_or_uses_active_rule(tmp_path, monkeypatch):
    root, _, db, _, _ = _prepare(tmp_path)
    controller = ResultsController(root, settings_provider=lambda: DesktopSettings("sqlite", str(db)))
    case, = controller.list_open_validation_cases()
    read = controller._require_run_in_report

    def incomplete_proof(*args, **kwargs):
        run = read(*args, **kwargs)
        run["source_provenance"]["rule_sha256"] = "0"*64
        return run

    monkeypatch.setattr(controller, "_require_run_in_report", incomplete_proof)
    page = controller.render_validation_page(case, 0, evidence=True)
    assert page.image_data and "OldValue" in page.review["text"]
    assert page.review["hits"] == {}


def test_repeated_value_and_second_page(tmp_path):
    from webview_fixture import prepare
    from src.application.api import create_desktop_services
    prepare(tmp_path)
    service = create_desktop_services(tmp_path).results
    case = next(c for c in service.list_open_validation_cases() if c.assay_name == "Anti-MPO IgG")
    evidence = service.render_validation_page(case, 0, evidence=True).review
    assert evidence["hits"]["S1_SOLL"][0]["page"] == 0
    assert evidence["hits"]["S1_IST"][0]["page"] == 1
    for key in ("S1_SOLL", "S1_IST"):
        pos = evidence["hits"][key][0]
        assert evidence["text"][pos["start"]:pos["end"]] == "1,690"
