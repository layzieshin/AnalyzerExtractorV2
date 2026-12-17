import hashlib
import json
from pathlib import Path
import shutil

import pytest

from src.assaycandidate.api import assay_bindings, load_known_assay_keys
from src.assaychooser.api import detect_assays
from src.contentsplitter.api import split_assay_sections
from src.ruleresolver.api import resolve_ruleset, validate_rules_integrity

ROOT = Path(__file__).resolve().parents[1]



def _new_id(root, monkeypatch, text):
    from src.rulesuite.api import check_shared_rule
    from test_rulesuite_identity_cases import _observe, _parser, _project

    store = _project(root)
    case = _observe(root, store, text, payload=b"imported")[0]
    _parser(monkeypatch, {b"imported": text})
    return lambda **kwargs: check_shared_rule(str(root), case["case_id"], store_path=str(store),
        expected_identity_token=case["identity_token"], source_assay_key="(1111)",
        expected_rule_sha256=case["candidate_assays"][0]["rule_sha256"],
        paths={s["source_id"]: s["pdf_path"] for s in case["sources"]}, **kwargs)


def test_confirm_shared_after_exact_preview(tmp_path, monkeypatch):
    from src.rulesuite.api import list_assay_identity_cases
    from test_rulesuite_identity_cases import _block

    check = _new_id(tmp_path, monkeypatch, _block())
    path = tmp_path / "rules" / "index.json"
    before = path.read_bytes()
    preview = check()
    assert preview["ok"] and preview["reports"][0]["fields"] == {"value": "42"}
    assert before == path.read_bytes()
    check(confirmation=preview["token"])
    assert set(assay_bindings(json.loads(path.read_bytes()))) == {"(1111)", "(2222)"}
    assert not (tmp_path / "rules" / "drafts").exists()
    assert list_assay_identity_cases(str(tmp_path), store_path=str(tmp_path / "results.sqlite3"))[0]["status"] == "activated"


@pytest.mark.parametrize("changed", [True, False])
def test_shared_rejects_replaced_pdf_or_incomplete_fields(tmp_path, monkeypatch, changed):
    from src.rulesuite.api import RuleSuiteError
    from test_rulesuite_identity_cases import _block

    check = _new_id(tmp_path, monkeypatch, _block(value="42" if changed else ""))
    preview = check()
    assert preview["ok"] == changed
    if changed:
        (tmp_path / "input.pdf").write_bytes(b"other")
    with pytest.raises(RuleSuiteError):
        check(confirmation=preview["token"])
    assert set(assay_bindings(json.loads((tmp_path / "rules/index.json").read_bytes()))) == {"(1111)"}


@pytest.mark.parametrize("change", ["index", "rule", "pdf", "draft", "case"])
def test_direct_confirmation_requires_unchanged_sources(tmp_path, monkeypatch, change):
    from src.application.api import create_desktop_services
    from src.rulesuite.api import RuleSuiteError, create_blank_draft
    from test_rulesuite_identity_cases import _block, _parser, _project, _observe

    _project(tmp_path)
    rules = create_desktop_services(tmp_path).rules
    pdf = tmp_path / "source.pdf"
    pdf.write_bytes(b"selected")
    _parser(monkeypatch, {b"selected": _block()})
    doc = rules.get_assay_text(str(pdf), "(1111)", "Assay A")
    identity = doc["identity"]
    args = dict(identity=identity, target=identity["targets"][0], pdf_path=str(pdf),
                pdf_sha256=doc["source_sha256"], section=doc["assay_block"])
    preview = rules.check_editor_assignment(**args)
    assert preview["ok"]
    index = tmp_path / "rules/index.json"
    if change == "index":
        index.write_bytes(index.read_bytes() + b" ")
    elif change == "rule":
        rule = tmp_path / "rules/assay0.json"
        rule.write_bytes(rule.read_bytes() + b" ")
    elif change == "draft":
        create_blank_draft(str(tmp_path), "(2222)", "Assay A")
    elif change == "case":
        _observe(tmp_path, tmp_path / "different.sqlite", _block())
    else:
        pdf.write_bytes(b"replaced")
    before = index.read_bytes()
    with pytest.raises(RuleSuiteError):
        rules.check_editor_assignment(**args, confirmation=preview["token"])
    assert index.read_bytes() == before


def test_shared_draft_tests_another_registered_id(tmp_path, monkeypatch):
    from src.rulesuite.api import create_draft, create_authoring_proof, verify_authoring_proof
    from test_rulesuite_identity_cases import _block, _parser

    check = _new_id(tmp_path, monkeypatch, _block())
    check(confirmation=check()["token"])
    draft = create_draft(str(tmp_path), "(1111)")
    other = tmp_path / "other.pdf"
    other.write_bytes(b"other")
    _parser(monkeypatch, {b"imported": _block(), b"other": _block(key="(1111)")})
    proof = create_authoring_proof(str(tmp_path), "(1111)", draft, str(tmp_path / "input.pdf"),
        automatic_sources=lambda: ({"path": str(other), "local": True,
                                    "sha256": hashlib.sha256(b"other").hexdigest()},))
    assert proof["secondary"]["status"] == "passed", proof
    assert verify_authoring_proof(str(tmp_path), "(1111)", draft)["ok"]
    index = tmp_path / "rules/index.json"
    index.write_text(index.read_text().replace("(2222)", "(3333)"))
    assert not verify_authoring_proof(str(tmp_path), "(1111)", draft)["ok"]



def legacy(tmp_path):
    rules = tmp_path / "rules"
    shutil.copytree(ROOT / "rules", rules, ignore=shutil.ignore_patterns("drafts", "history", "inactive"))
    index = json.loads((rules / "index.json").read_bytes())
    for row in list(index["assays"]):
        # Reproduce the 2.5.3 inventory, before five later manufacturer IDs.
        for key in row.pop("additional_assay_keys", []):
            if key not in {"(e9f6)", "(78ed)", "(1c39)", "(2d71)"}:
                continue
            value = json.loads((rules / row["ruleset_file"]).read_bytes())
            value["assay_key"] = key
            name = value["assay_name"] + " " + key + ".json"
            (rules / name).write_text(json.dumps(value), encoding="utf-8")
            index["assays"].append(dict(assay_key=key, ruleset_file=name))
    (rules / "index.json").write_text(json.dumps(index))
    return rules


def test_confirmed_consolidation_keeps_all_keys_and_rule_contents(tmp_path):
    from src.rulesuite.api import consolidate_rules, preview_consolidation
    rules = legacy(tmp_path)
    p = rules / "index.json"
    files = {f.name: f.read_bytes() for f in rules.glob("*.json")}
    old = {key: resolve_ruleset(key, str(rules), str(p)).data for key in load_known_assay_keys(str(p))}
    assert len(old) == 25
    preview = preview_consolidation(str(tmp_path))
    assert len(preview["pairs"]) == 4 and not (tmp_path / "storage").exists()
    outcome = consolidate_rules(str(tmp_path), preview["token"])
    assert outcome["count"] == 4
    assert {f.name: (Path(outcome["backup"]) / f.name).read_bytes() for f in rules.glob("*.json")} == {
        f.name: files[f.name] for f in rules.glob("*.json")}
    assert all((Path(outcome["backup"]) / f).read_bytes() == raw for f, raw in files.items())
    assert len(json.loads(p.read_bytes())["assays"]) == 21
    assert set(old) == load_known_assay_keys(str(p))
    for k, data in old.items():
        new = resolve_ruleset(k, str(rules), str(p))
        assert new.assay_key == k and {**new.data, "assay_key": k} == data
    assert not any(validate_rules_integrity(str(rules), str(p)).values())
    assert consolidate_rules(str(tmp_path), preview["token"]) == {"count": 0}


def test_custom_draft_and_stale_preview(tmp_path):
    from src.rulesuite.api import consolidate_rules, preview_consolidation, RuleSuiteError
    rules = legacy(tmp_path)
    preview = preview_consolidation(str(tmp_path))
    (rules / "drafts").mkdir()
    (rules / "drafts/78ed.draft.json").write_text('{"assay_key":"(78ed)"}')
    item = rules / "Anti-DFS70 IgG.json"
    changed = json.loads(item.read_bytes())
    changed["custom"] = True
    item.write_text(json.dumps(changed))
    with pytest.raises(RuleSuiteError):
        consolidate_rules(str(tmp_path), preview["token"])
    preview = preview_consolidation(str(tmp_path))
    assert {p["secondary"] for p in preview["pairs"] if p["reason"]} == {"(1c39)", "(78ed)"}
    assert consolidate_rules(str(tmp_path), preview["token"])["count"] == 2
    assert json.loads(item.read_bytes())["custom"]


def test_failed_moves_recover(tmp_path, monkeypatch):
    from src.rulesuite.api import consolidate_rules, preview_consolidation, RuleSuiteError
    rules = legacy(tmp_path)
    before = {f.name: f.read_bytes() for f in rules.glob("*.json")}
    real = Path.rename
    def fail_one(file, target):
        if file.parent == rules and "78ed" in file.name:
            raise OSError("locked")
        return real(file, target)
    monkeypatch.setattr(Path, "rename", fail_one)
    with pytest.raises(RuleSuiteError):
        consolidate_rules(str(tmp_path), preview_consolidation(str(tmp_path))["token"])
    assert {f.name: f.read_bytes() for f in rules.glob("*.json")} == before


PAIRS = {"(42d4)": "(e9f6)", "(1c9e)": "(78ed)", "(0437)": "(1c39)", "(0753)": "(2d71)"}


def shared(tmp_path):
    rules = tmp_path / "rules"
    rules.mkdir()
    name = "ANA Screen IgG.json"
    shutil.copyfile(ROOT / "rules" / name, rules / name)
    index = rules / "index.json"
    index.write_text(json.dumps({"assays": [{"assay_key": "(1c9e)", "ruleset_file": name,
                                            "additional_assay_keys": ["(78ed)"]}]}))
    return index


def test_same_device_and_lot_keep_two_statistical_identities(tmp_path):
    import sqlite3
    from test_application_qualitycontrol import services_for
    from test_qualitycontrol_profiles_lots import fixture
    from test_rulesuite_identity_cases import _project

    spec, _ = fixture(tmp_path)
    _project(tmp_path, (("A", "Assay A"),))
    path = tmp_path / "rules/index.json"
    index = json.loads(path.read_bytes())
    index["assays"][0]["additional_assay_keys"] = ["B"]
    path.write_text(json.dumps(index))
    with sqlite3.connect(spec["path"]) as conn:
        conn.execute("UPDATE runs SET assay_key='B' WHERE id=2")
    services = services_for(tmp_path, spec)
    a, b = services.results.list_qc_lots()
    assert a.kit_lot == b.kit_lot and a.device_id == b.device_id
    assert a.lot_key != b.lot_key and a.profile_options and a.profile_options == b.profile_options
    assert a.assay_name == b.assay_name == "Assay A"
    choices = services.active_fields()
    assert set(choices) == {"A"}
    assert choices["A"]["name"] == "Assay A"
    assert choices["A"]["keys"] == ["A", "B"]
    for row in (a, b):
        source = services.results.get_qc_lot_detail(row).source_manifest
        assert source["assay_key"] == row.assay_key
        assert len(source["population"]) == 1


def test_webview_merge_requires_preview_and_single_confirmation(tmp_path):
    from interfaces.webview.authoring import Studio
    from interfaces.webview.review import RequestError
    from src.application.rules_controller import RuleSuiteController

    legacy(tmp_path)
    studio = Studio(RuleSuiteController(tmp_path))
    before = studio.handle("ruleList", {}, ())
    assert sum(r["kind"] == "active" for r in before) == 25
    with pytest.raises(RequestError):
        studio.handle("ruleMergeConfirm", {"confirmation": "invented"}, ())
    data = studio.handle("ruleMergePreview", {}, ())
    assert len(data["pairs"]) == 4
    args = {"confirmation": data["confirmation"]}
    assert studio.handle("ruleMergeConfirm", args, ())["count"] == 4
    with pytest.raises(RequestError):
        studio.handle("ruleMergeConfirm", args, ())
    rows = studio.handle("ruleList", {}, ())
    active = [r for r in rows if r["kind"] == "active"]
    assert len(active) == 21 and sum(len(r["keys"]) for r in active) == 25
    assert {r["file"] for r in rows if r["kind"] != "active"} == {r["file"] for r in before if r["kind"] != "active"}


def test_two_headers_one_rule(tmp_path):
    p = shared(tmp_path)
    assert not any(validate_rules_integrity(str(p.parent), str(p)).values())
    assert load_known_assay_keys(str(p)) == {"(1c9e)", "(78ed)"}
    text = "ANA Screen IgG (1c9e)\nFirst\nANA Screen IgG (78ED)\nSecond"
    sections = split_assay_sections(text)
    keys = [r.assay_key for r in detect_assays(text, str(p), sections=sections)]
    assert keys == ["(1c9e)", "(78ed)"]
    a, b = [resolve_ruleset(k, str(p.parent), str(p)) for k in keys]
    assert a.assay_key != b.assay_key and a.primary_assay_key == b.primary_assay_key
    assert a.source_text == b.source_text and a.source_sha256 == b.source_sha256
    assert b.binding["matched_key"] == "(78ed)"
    from src.ruleresolver.api import verifies_rule_binding
    frozen = {"ruleset": b.data, "ruleset_file": b.ruleset_file, "rule_binding": b.binding}
    assert verifies_rule_binding(frozen, "(78ed)")
    assert not verifies_rule_binding(frozen, "(1c9e)")
    assert not verifies_rule_binding({**frozen, "rule_binding": None}, "(78ed)")
    assert not verifies_rule_binding({**frozen, "rule_binding": {**b.binding, "index": "{}"}}, "(78ed)")
    assert not any("First" in s.text and "Second" in s.text for s in sections)


@pytest.mark.parametrize("aliases", ["(1234)", [""], [None], ["(1C9E)"], ["(78ed)", "(78ED)"]])
def test_bad_keys(aliases):
    with pytest.raises(ValueError):
        assay_bindings({"assays": [{"assay_key": "(1c9e)", "additional_assay_keys": aliases}]})
    with pytest.raises(ValueError):
        assay_bindings({"assays": [{"assay_key": "(1c9e)", "additional_assay_keys": ["(78ed)"]},
                                   {"assay_key": "(78ED)"}]})
