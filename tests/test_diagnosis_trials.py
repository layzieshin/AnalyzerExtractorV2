"""Diagnosis preview uses exact report sections, with no draft before adoption."""
import json
from pathlib import Path
import fitz
import pytest
from interfaces.webview.desktop import RequestError
from src.application.api import create_desktop_services
from test_webview_operations import client
from webview_fixture import prepare, report


def diagnose(tmp_path, mixed=False, variant="unique"):
    prepare(tmp_path, desktop=True)
    if variant != "ambiguous":
        # Synthetic column layouts: exact hits, header-only, partial or no matching control.
        src = tmp_path / "rules/rule0.json"
        rule = json.loads(src.read_bytes())
        fields = rule["extract_rules"]["fields"]
        keep = fields[:8]
        if variant in ("unique", "partial"):
            keep.append(next(f for f in fields if f["key"]=="PCQ1_IST"))
        if variant in ("partial", "red"):
            keep.append({"key":"ABSENT","regex":"NoSuchField (.+)"})
        rule["extract_rules"]["fields"] = keep
        rule["excel_rules"]["column_mapping"] = {f["key"]:f["key"] for f in keep}
        src.write_text(json.dumps(rule), encoding="utf-8")
    s = create_desktop_services(tmp_path)
    pdf = tmp_path / "unknown.pdf"
    with fitz.open() as out:
        for i, (name,key) in enumerate(([("Anti-MPO IgG","(9000)")] if mixed else []) + [("Unknown","(9876)")]):
            part = tmp_path / f"part{i}.pdf"
            report(part,name,key,"NewPlate","11:23:59","E260827CC",actual=117 if i else 106)
            with fitz.open(part) as src:
                out.insert_pdf(src)
        out.save(pdf)
    s.import_for_session("XY",active=lambda:True,paths=[str(pdf)])
    call = client(s)
    row, = call("diagnoses")
    info = call("diagnosis",id=row["id"])
    unknown = next(c for c in info["candidates"] if c["canCreate"])
    args = dict(id=row["id"],candidate=unknown["id"],template=next(t["id"] for t in info["templates"] if "MPO" in t["name"]))
    return call, args, pdf


@pytest.mark.parametrize("mixed", [False, True])
def test_exact_section_and_explicit_copy(tmp_path, mixed):
    call, args, _ = diagnose(tmp_path, mixed)
    src = tmp_path/"rules/rule0.json"
    before = src.read_bytes()
    trial = call("diagnosisTest",**args)
    assert trial["grade"] == "green", trial
    assert next(f for f in trial["fields"] if f["key"]=="PCQ1_IST")["value"] == ("117" if mixed else "106")
    assert not list((tmp_path/"rules/drafts").glob("*.json"))
    result = call("diagnosisCopy",**args,ticket=trial["ticket"],confirm=True)
    assert call("ruleDiagnosis",id=result["editor"])
    draft, = (tmp_path/"rules/drafts").glob("*.draft.json")
    data = json.loads(draft.read_bytes())
    assert data["assay_key"]=="(9876)" and data["assay_name"]=="Unknown"
    assert src.read_bytes()==before
    with pytest.raises(RequestError):
        call("diagnosisCopy",**args,ticket=trial["ticket"],confirm=True)


@pytest.mark.parametrize("variant,grade", [("header","yellow"),("ambiguous","yellow"),("partial","yellow"),("red","red")])
def test_header_only_missing_and_multiple_results(tmp_path,variant,grade):
    call, args, _ = diagnose(tmp_path,variant=variant)
    check = call("diagnosisTest",**args)
    assert check["grade"] == grade
    if variant=="ambiguous":
        assert any(f["status"]=="multiple" for f in check["fields"])
    if variant=="header":
        assert len(check["fields"])==8 and "Nur Kopfdaten" in check["reason"]
    assert not list((tmp_path/"rules/drafts").glob("*.json"))


def test_partial_job_stays_visible_when_catalogue_changes(tmp_path):
    call, args, _ = diagnose(tmp_path, mixed=True)
    index = tmp_path / "rules/index.json"
    catalogue = json.loads(index.read_bytes())
    rule = json.loads((tmp_path / "rules/rule0.json").read_bytes())
    rule.update(assay_name="Unknown", assay_key="(9876)")
    (tmp_path / "rules/new.json").write_text(json.dumps(rule), encoding="utf-8")
    catalogue["assays"].append({"assay_key":"(9876)", "ruleset_file":"new.json"})
    index.write_text(json.dumps(catalogue), encoding="utf-8")
    row, = call("diagnoses")
    assert "Teilbericht" in row["title"]
    detail = call("diagnosis", id=row["id"])
    assert detail["partial"] and not detail["retry"]
    assert detail["candidates"] and all(not c["canCreate"] for c in detail["candidates"])


@pytest.mark.parametrize("change", ["pdf","rule"])
def test_changed_input_cannot_be_copied(tmp_path, change):
    call, args, pdf = diagnose(tmp_path)
    trial = call("diagnosisTest", **args)
    target = pdf if change=="pdf" else tmp_path/"rules/rule0.json"
    target.write_bytes(target.read_bytes()+b" ")
    with pytest.raises(RequestError):
        call("diagnosisCopy",**args,ticket=trial["ticket"],confirm=True)
    assert not list((tmp_path/"rules/drafts").glob("*.json"))
