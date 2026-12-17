from pathlib import Path
import pytest

from interfaces.webview.desktop import RequestError, Session
from src.application.api import create_desktop_services
from test_rulesuite import _setup_project, _v2_draft, _v2_pdf, _v2_source


def studio(root):
    services = create_desktop_services(root)
    app = Session(services.results, services=services)
    token = app.request("login", "", {"initials": "QA"})["token"]

    def call(action, *, pdf=None, **args):
        return app.request("rule"+action, token, args, [str(pdf)] if pdf else ())

    return services, call


def test_different_measurements_stop_import_and_show_physical_page_in_editor(tmp_path):
    import fitz
    from src.application.api import friendly_processing_message
    from src.jobcontroller.api import submit

    root = _setup_project(tmp_path)
    _v2_draft(root)
    pdf = root / "different.pdf"
    with fitz.open() as document:
        for time in ("12:30:00", None, "12:32:00"):
            page = document.new_page()
            if time:
                page.insert_text((40, 50), "\n".join([
                    "Validationskriterien erfüllt", "Assay A", f"Plattenname: P01 Zeit: {time}",
                    "Anwender: Operator Datum: 01.01.2026", r"Test: C:\Assays\Assay A.asy (1111)", "Lot: A1"]))
        document.save(pdf)
    imported = submit(str(pdf), str(root), sqlite_path=str(root / "isolated.sqlite"), device_id="SYNTHETIC")
    assert imported.status == "FAILED" and not imported.details.get("writes")
    hint = friendly_processing_message(imported.details["error"])
    assert "Seite 3" in hint and "Messzeit" in hint and "getrennte PDFs" in hint
    _, call = studio(root)
    row = next(i for i in call("List") if i["kind"] == "draft")
    initial = call("Open", id=row["id"])
    doc = call("Pdf", pdf=pdf, ticket=initial["ticket"])["document"]
    assert doc["textHint"] == hint
    assert not doc["text"] and not doc["rows"] and doc["page"]


def test_unknown_key_does_not_hide_two_page_editor_section(tmp_path):
    import fitz
    root = _setup_project(tmp_path)
    _v2_draft(root)
    pdf = root / "changed.pdf"
    with fitz.open() as document:
        for body in ("Lot: A1\nDate: 2026-01-01", "Continuation\nOther assay (2222)\nNot part of A"):
            document.new_page().insert_text((40, 50), "\n".join([
                "Validationskriterien erfüllt", "Assay A", "Plattenname: P01 Zeit: 12:30:00",
                "Anwender: Operator Datum: 01.01.2026", r"Test: C:\Assays\Assay A.asy (26e3)", body]))
        document.save(pdf)
    s, call = studio(root)
    expected = s.rules.get_assay_text(str(pdf), "(26e3)", "Assay A")["assay_block"]
    assert "Continuation" in expected and "Not part of A" not in expected
    row = next(i for i in call("List") if i["kind"] == "draft")
    initial = call("Open", id=row["id"])
    data = call("Pdf", pdf=pdf, ticket=initial["ticket"])
    assert data["document"]["text"] == expected
    assert data["document"]["identity"]["key"] == "(26e3)"
    assert data["document"]["rows"]
    assert s.rules.manufacturer_keys("(1111)") == ("(1111)",)


@pytest.mark.parametrize("title", [
    "Assay A (2222)", "Assay A plus (26e3)", "Assay A (26e3)\nAssay A (abcd)",
])
def test_preview_never_guesses_or_reassigns_another_rule(tmp_path, title):
    root = _setup_project(tmp_path)
    services, _ = studio(root)
    pdf = _v2_pdf(root / "mixed.pdf", header=title)
    source = services.rules.get_assay_text(str(pdf), "(1111)", "Assay A")
    assert not source["assay_block"] and "identity" not in source


@pytest.mark.parametrize("existing", [False, True])
def test_assign_in_editor_checks_active_rule_and_pending_sources(tmp_path, existing):
    import fitz
    import json
    from test_rulesuite_identity_cases import _project, _block
    from src.jobcontroller.api import submit
    from src.rulesuite.api import list_assay_identity_cases
    _project(tmp_path, (("(1111)", "Assay A"), ("(3333)", "Assay A")))
    s, call = studio(tmp_path)
    store = s.settings.load().sqlite_path

    def create_pdf(filename, value):
        path = tmp_path / filename
        with fitz.open() as document:
            document.new_page().insert_text((40, 50), _block(value=value))
            document.save(path)
        return path

    if existing:
        source = create_pdf("earlier.pdf", "41")
        job = submit(str(source), str(tmp_path), sqlite_path=store, device_id="TEST")
        assert job.details["error"] == "assay_identity_change_pending"
    index = tmp_path / "rules/index.json"
    original = index.read_bytes()
    initial = call("Open", id=next(i["id"] for i in call("List") if i["key"] == "(1111)"))
    pdf = create_pdf("editor.pdf", "42")
    data = call("Pdf", pdf=pdf, ticket=initial["ticket"])
    assert len(data["document"]["identity"]["targets"]) == 2
    args = {"ticket": data["ticket"], "target": "(1111)"}
    with pytest.raises(RequestError):
        call("Proof", ticket=data["ticket"])
    with pytest.raises(RequestError):
        call("AssignmentConfirm", **args, confirm=True)
    checked = call("AssignmentCheck", **args)
    assert checked["ok"] and len(checked["reports"]) == (2 if existing else 1)
    with pytest.raises(RequestError):
        call("AssignmentConfirm", **{**args, "target": "(3333)"}, confirm=True, confirmation=checked["confirmation"])
    assert index.read_bytes() == original
    checked = call("AssignmentCheck", **args)
    result = call("AssignmentConfirm", **args, confirm=True, confirmation=checked["confirmation"])
    assert result["document"]["identity"] is None
    assert result["keys"] == ("(1111)", "(2222)")
    assert json.loads(index.read_bytes())["assays"][0]["additional_assay_keys"] == ["(2222)"]
    cases = list_assay_identity_cases(str(tmp_path), store_path=store)
    assert [case["status"] for case in cases] == (["activated"] if existing else [])
    if not existing:
        assert not (tmp_path / "jobs").exists()


def test_select_capture_edit_and_history(tmp_path):
    root = _setup_project(tmp_path)
    draft = Path(_v2_draft(root))
    pdf = _v2_pdf(root/"primary.pdf")
    s, call = studio(root)
    row = next(i for i in call("List") if i["kind"] == "draft")
    initial = call("Open", id=row["id"])
    data = call("Pdf", pdf=pdf, ticket=initial["ticket"])
    doc = data["document"]
    pos = doc["text"].index("RAW_ONLY")
    hit = doc["hits"]["test"][0]
    assert hit["start"] == pos and hit["page"] == 0
    args = {"ticket": data["ticket"]}
    hint = call("Suggest", start=pos, end=hit["end"], **args)
    assert hint["builder"]["spec"]["expected_value"] == "RAW_ONLY_932742"
    pattern = call("Build", spec={"value_type":"token","left_marker":"Test:"}, **args)
    assert pattern["test"]["value"] == "RAW_ONLY_932742"
    original = s.rules.load_draft(str(draft))
    new = call("Duplicate", key="test", newKey="COPY", **args)
    with pytest.raises(RequestError):
        call("Remove", key="date", **args)
    form = dict(key="NEW", regex=r"Lot:\s*(\w+)", required=True, search={"line":1}, dedupe=True, column="Z")
    replaced = call("Replace", key="COPY", form=form, ticket=new["ticket"])
    assert "NEW" in replaced["data"]["extract_rules"]["dedupe_fields"]
    assert replaced["data"]["excel_rules"]["column_mapping"]["NEW"] == "Z"
    back = call("Undo", ticket=replaced["ticket"])
    assert back["data"] == new["data"]
    redo = call("Redo", ticket=back["ticket"])
    assert redo["data"] == replaced["data"]
    s.rules.save_draft(str(draft), original)
    with pytest.raises(RequestError):
        call("Remove", key="date", ticket=redo["ticket"])


@pytest.mark.parametrize("second", ["absent", "valid", "failed"])
def test_one_pdf_and_exact_attempt(tmp_path, second):
    root = _setup_project(tmp_path)
    _v2_draft(root)
    primary = _v2_pdf(root/"primary.pdf")
    s, call = studio(root)
    if second != "absent":
        src = _v2_pdf(root/"second.pdf", value="SECOND", date="" if second=="failed" else "2026-03-03")
        s.rules._authoring_source_reader = lambda **kw: iter([_v2_source(src)])
    item = next(i for i in call("List") if i["kind"]=="draft")
    data = call("Open", id=item["id"])
    data = call("Pdf", ticket=data["ticket"], pdf=primary)
    args = {"ticket":data["ticket"]}
    proof = call("Proof", **args)
    assert proof["secondary"]["status"] == {"absent":"not_available","valid":"passed","failed":"failed"}[second]
    assert proof["ready"] == (second != "failed")
    with pytest.raises(RequestError):
        call("Activate", attempt=proof["attempt"], confirm=False, **args)
    if second != "failed":
        call("Activate", attempt=proof["attempt"], confirm=True, **args)
    else:
        with pytest.raises(RequestError):
            call("Activate", attempt=proof["attempt"], confirm=True, **args)


@pytest.mark.parametrize("kind", ["valid", "copy", "changed", "foreign", "incomplete", "after_test", "missing"])
def test_manual_secondary_is_explicit_and_never_skipped(tmp_path, kind):
    root = _setup_project(tmp_path)
    draft = _v2_draft(root)
    primary = _v2_pdf(root / "primary.pdf")
    other = _v2_pdf(root / "selected.pdf", value="SECOND",
                    header="Instrument Alpha (2222)" if kind == "foreign" else "Instrument Alpha (1111)",
                    date="" if kind == "incomplete" else "2026-03-03")
    if kind == "copy":
        other.write_bytes(primary.read_bytes())
    if kind == "missing":
        other = root / "not-available.pdf"
    s, call = studio(root)
    s.rules._authoring_source_reader = lambda **kw: iter(())
    initial = call("Open", id=next(i["id"] for i in call("List") if i["kind"] == "draft"))
    ticket = call("Pdf", pdf=primary, ticket=initial["ticket"])["ticket"]
    previous = call("Proof", ticket=ticket)
    assert previous["ready"] and previous["secondary"]["status"] == "not_available"
    assert call("SecondaryPdf", ticket=ticket) is None
    change = call("SecondaryPdf", pdf=other, ticket=ticket)
    ticket = change["ticket"]
    assert change["secondaryFile"] == other.name
    with pytest.raises(RequestError):
        call("Activate", ticket=ticket, attempt=previous["attempt"], confirm=True)
    if kind == "changed":
        other.write_bytes(b"changed")
    proof = call("Proof", ticket=ticket)
    passed = kind in {"valid", "after_test"}
    assert proof["ready"] == passed
    assert proof["secondary"]["status"] == ("passed" if passed else "failed")
    if passed:
        assert proof["secondary"]["data"]["test"] == "SECOND"
        receipt = s.rules.verify_authoring_proof("(1111)", draft)["proof"]
        assert receipt["version"] == 2 and receipt["secondary"]["source"]["kind"] == "manual_pdf"
        assert "data" not in receipt["secondary"]
    if kind == "valid":
        assert call("Activate", ticket=ticket, attempt=proof["attempt"], confirm=True)["activated"]
        return
    if kind == "after_test":
        other.write_bytes(b"replaced")
    with pytest.raises(RequestError):
        call("Activate", ticket=ticket, attempt=proof["attempt"], confirm=True)
    automatic = call("SecondaryAuto", ticket=ticket)
    assert not automatic["secondaryFile"]
    assert call("Proof", ticket=automatic["ticket"])["secondary"]["status"] == "not_available"


def test_lifecycle_and_bound_discard(tmp_path):
    root = _setup_project(tmp_path)
    original = root/"rules"/"AssayA.json"
    baseline = original.read_bytes()
    s, call = studio(root)
    active = next(i for i in call("List") if i["kind"]=="active" and i["key"]=="(1111)")
    call("Open", id=active["id"])
    row = next(i for i in call("List") if i["kind"]=="draft")
    receipt = call("Prepare", id=row["id"], operation="discard")
    with pytest.raises(RequestError):
        call("Confirm", id=row["id"], confirmation="old")
    entries = call("Confirm", id=row["id"], **receipt)
    assert not any(i["kind"]=="draft" for i in entries)
    assert original.read_bytes()==baseline


def test_missing_preview_preserves_committed_edit_and_ticket(tmp_path):
    root = _setup_project(tmp_path)
    _v2_draft(root)
    pdf = _v2_pdf(root/"primary.pdf")
    _, call = studio(root)
    row = next(i for i in call("List") if i["kind"]=="draft")
    initial = call("Open", id=row["id"])
    item = call("Pdf", pdf=pdf, ticket=initial["ticket"])
    result = call("Build", ticket=item["ticket"], spec={"value_type":"token","left_marker":"Test:"},
                  existing={"line":3}, useSearch=False)
    assert not result["test"]["matched"]
    pdf.rename(root/"moved.pdf")
    changed = call("Duplicate", ticket=item["ticket"], key="test", newKey="COPY")
    assert changed["document"] is None and "PDF" in changed["note"]
    assert any(row["key"]=="COPY" for row in changed["data"]["extract_rules"]["fields"])
    assert call("Undo", ticket=changed["ticket"])["data"]==initial["data"]
