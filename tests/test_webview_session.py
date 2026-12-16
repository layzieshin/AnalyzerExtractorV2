import json

import pytest

from interfaces.webview.desktop import RequestError, Session


def test_private_session():
    session = Session(None)
    for value in (None, 42, "", " ", "XX\n"):
        with pytest.raises(RequestError):
            session.request("login", "", {"initials": value})
    login = session.request("login", "", {"initials": " AB "})
    assert login["initials"] == "AB"
    with pytest.raises(RequestError):
        session.request("login", "", {"initials": "BB"})
    assert session.request("logout", login["token"], {}) == {}
    assert not session.initials
    other = session.request("login", "", {"initials": "BB"})
    assert other["token"] != login["token"]
    with pytest.raises(RequestError):
        session.request("logout", login["token"], {})


def test_no_arbitrary_actions():
    session = Session(None)
    for line in ("{", "[]", "x" * 17000, '{"id":5,"action":"__init__"}'):
        assert "error" in json.loads(session.reply(line))


def test_original_changed_after_open_blocks_final_approval_and_invalidates_ticket(tmp_path):
    from src.application.api import DesktopSettings, ResultsController
    from test_jobcontroller_reanalysis import _prepare
    from webview_fixture import report

    root, pdf, db, _, _ = _prepare(tmp_path)
    results = ResultsController(root, settings_provider=lambda: DesktopSettings("sqlite", str(db)))
    session = Session(results)
    token = session.request("login", "", {"initials": "QA"})["token"]
    entry, = session.request("queue", token, {})
    case = session.request("open", token, {"id": entry["id"]})
    args = {"ticket": case["ticket"], "keys": [row["key"] for row in case["rows"]], "final": True}
    original = pdf.read_bytes()
    report(pdf, "Assay A", "(1111)", "CHANGED", "12:45:00", "NEW")
    with pytest.raises(RequestError, match="Original-PDF"):
        session.request("confirm", token, args)
    pdf.write_bytes(original)
    with pytest.raises(RequestError, match="veraltet"):
        session.request("confirm", token, args)
    assert len(results.list_open_validation_cases()) == 1


def test_real_review_workflow(tmp_path):
    from src.application.api import DesktopSettings, ResultsController
    from test_jobcontroller_reanalysis import _prepare, _rule

    root, _, db, _, _ = _prepare(tmp_path)
    results = ResultsController(root, settings_provider=lambda: DesktopSettings("sqlite", str(db)))
    session = Session(results)
    token = session.request("login", "", {"initials": "QA"})["token"]

    def call(action, **args):
        return session.request(action, token, args)

    entry, = call("queue")
    current = call("open", id=entry["id"])
    assert current["page"] and not current["blocked"]
    (root / "rules" / "a.json").write_text(json.dumps(_rule(updated=True)), encoding="utf-8")
    pending = call("analyze", ticket=current["ticket"])
    assert pending["compare"]["accept"] and pending["compare"]["keep"]
    assert "rule_source_text" not in json.dumps(pending)
    assert pending["rows"][-1] == {"key":"value", "value":"old1", "next":"new1", "changed":True}
    with pytest.raises(RequestError):
        call("confirm", ticket=pending["ticket"], keys=["PLATTE"], final=False)
    selected = call("accept_new", ticket=pending["ticket"])
    assert selected["rows"][-1]["value"] == "new1"
    hit = selected["hits"]["value"][0]
    assert selected["text"][hit["start"]:hit["end"]] == "new1"
    keys = [field["key"] for field in selected["rows"]]
    with pytest.raises(RequestError):
        call("confirm", ticket=selected["ticket"], keys=keys[1:], final=True)
    partial = call("confirm", ticket=selected["ticket"], keys=keys[:2], final=False)
    assert partial["start"] == 2
    with pytest.raises(RequestError):
        call("confirm", ticket=selected["ticket"], keys=keys[2:], final=True)
    assert len(results.list_open_validation_cases()) == 1
    back = call("back", ticket=partial["ticket"])
    assert back["start"] == 0
    saved = call("confirm", ticket=back["ticket"], keys=keys, final=True, initials="XX")
    assert saved["saved"]
    with pytest.raises(RequestError):
        call("confirm", ticket=back["ticket"], keys=keys, final=True)
    assert not results.list_open_validation_cases()
    case = session.review.case
    item = results.get_validation_case(case.report_id, case.run_id, store_path=case.store_path)
    assert item.current_validation.operator_initials == "QA"
