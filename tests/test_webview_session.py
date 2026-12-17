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


def test_editor_prefetch_rechecks_live_pdf_and_move_skips_render(tmp_path, monkeypatch):
    from unittest.mock import Mock

    import src.application.pdf_preview as preview
    from interfaces.webview.authoring import Studio
    from src.application.api import PdfPreviewError, create_desktop_services
    from webview_fixture import prepare

    prepare(tmp_path, desktop=True)
    studio = Studio(create_desktop_services(tmp_path).rules)
    row = next(r for r in studio.inventory() if r["name"] == "Anti-MPO IgG" and r["kind"] == "active")
    draft_path = studio.rules.open_active_as_draft(row["key"])["draft_path"]
    live = tmp_path / "20261216_MPO.pdf"
    render = Mock(wraps=preview.render_pdf_page)
    monkeypatch.setattr(preview, "render_pdf_page", render)
    opened = studio.open(draft_path, str(live))
    draft = studio.draft
    document = draft.document
    assert not document._worker.daemon
    document._worker.join(timeout=12)
    assert not document._worker.is_alive()
    assert [c.kwargs["page_index"] for c in render.call_args_list] == [0, 1]
    assert document.page(1)["page"]["number"] == 1
    assert document.page(0)["page"] == opened["document"]["page"]
    assert document.page(0)["hits"] == {}  # old geometry never reused
    key = opened["data"]["extract_rules"]["fields"][0]["key"]
    reply = draft.handle("ruleMove", dict(ticket=opened["ticket"], key=key, direction="to", targetIndex=2), ())
    assert reply["order"][2] == key and "document" not in reply
    assert len(draft.undo) == 1 and render.call_count == 2
    with pytest.raises(RequestError):
        draft.check(opened["ticket"])
    with pytest.raises(RequestError):
        document.page(True)
    live.write_bytes(b"modified")
    with pytest.raises(PdfPreviewError, match="geändert"):
        document.page(1)
    live.unlink()
    with pytest.raises(PdfPreviewError):
        document.page(0)
    assert render.call_count == 2


def test_review_page_return_reuses_exact_png_but_rechecks_verified_source(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    import src.application.results_controller as owner
    import src.ingestion.api as ingestion
    from src.application.api import create_desktop_services
    from webview_fixture import prepare

    prepare(tmp_path)
    render = Mock(wraps=owner.render_pdf_page)
    verify = Mock(wraps=ingestion.verified_pdf_source)
    monkeypatch.setattr(owner, "render_pdf_page", render)
    monkeypatch.setattr(ingestion, "verified_pdf_source", verify)
    session = Session(create_desktop_services(tmp_path).results)
    token = session.request("login", "", {"initials": "QA"})["token"]
    entry = next(r for r in session.request("queue", token, {}) if r["assay"] == "Anti-MPO IgG")
    opened = session.request("open", token, {"id": entry["id"]})
    page_one = session.request("page", token, {"ticket": opened["ticket"], "page": 1})
    unchanged_watch = [{"status": "skipped"}]
    session.workspace = SimpleNamespace(actions={"watch"}, tools=set(), handle=lambda *_: unchanged_watch)
    assert session.request("watch", token, {}) == unchanged_watch
    confirmed = session.request("confirm", token, {
        "ticket": opened["ticket"], "keys": [opened["rows"][0]["key"]], "final": False,
    })
    assert confirmed["ticket"] != opened["ticket"]
    returned = session.request("page", token, {"ticket": confirmed["ticket"], "page": 0})

    assert opened["page"]["count"] == 2 and opened["hits"]
    assert returned == opened["page"] and returned["src"] != page_one["src"]
    assert [call.kwargs["page_index"] for call in render.call_args_list] == [0, 1]
    assert verify.call_count == 3


@pytest.mark.parametrize("large", [False, True])
def test_review_preview_eviction_and_scope_lifetime(tmp_path, monkeypatch, large):
    from types import SimpleNamespace
    from unittest.mock import Mock

    import src.application.results_controller as owner
    from src.application.api import DesktopSettings, ResultsController
    from src.application.models import ReportPdfPage
    from test_jobcontroller_reanalysis import _prepare

    root, _, db, _, _ = _prepare(tmp_path, multiple=True)
    results = ResultsController(root, settings_provider=lambda: DesktopSettings("sqlite", str(db)))
    size = 18_000_001 if large else 3

    def fake_render(report_id, path, *, page_index, zoom, proof=None):
        return ReportPdfPage(report_id, page_index, 3, zoom, 1, 1, bytes([page_index]) * size,
                             {"text": "fresh evidence"} if proof else None)

    render = Mock(side_effect=fake_render)
    monkeypatch.setattr(owner, "render_pdf_page", render)
    session = Session(results)
    token = session.request("login", "", {"initials": "QA"})["token"]
    first, second = session.request("queue", token, {})
    opened = session.request("open", token, {"id": first["id"]})
    page = lambda i: session.request("page", token, {"ticket": opened["ticket"], "page": i})
    page(1)
    page(0)
    assert [c.kwargs["page_index"] for c in render.call_args_list] == ([0, 1, 0] if large else [0, 1])
    page(2)
    page(1)
    assert [c.kwargs["page_index"] for c in render.call_args_list][-2:] == [2, 1]

    # A same-report, different-assay case has its own scope and computes new evidence.
    opened = session.request("open", token, {"id": second["id"]})
    render_count = render.call_count
    assert opened["text"] == "fresh evidence"
    assert render.call_args.kwargs["proof"]
    assert len(results._review_pages) == 1
    assert all(p.review is None for cache in results._review_pages.values() for p in cache.values())
    assert page(0) == opened["page"]
    assert render.call_count == render_count

    session.workspace = SimpleNamespace(actions={"overview"}, tools=set(), handle=lambda *_: {})
    assert session.request("overview", token, {}) == {}
    assert not results._review_pages
    assert page(0) == opened["page"]  # Ticket remains valid; old pixels cannot be reused.
    assert render.call_count == render_count + 1
    opened = session.request("open", token, {"id": second["id"]})
    session.workspace = SimpleNamespace(
        actions={"watch"}, tools=set(), handle=lambda *_: [{"status": "DONE"}],
    )
    render_count = render.call_count
    assert session.request("watch", token, {}) == [{"status": "DONE"}]
    assert not results._review_pages
    assert page(0) == opened["page"]
    assert render.call_count == render_count + 1


@pytest.mark.parametrize("invalid", ["modified", "deleted", True, -1, 1000, 1])
def test_review_cache_never_masks_source_or_page_errors(tmp_path, monkeypatch, invalid):
    from unittest.mock import Mock

    import src.application.results_controller as owner
    from src.application.api import DesktopSettings, PdfPreviewError, ResultsController
    from test_jobcontroller_reanalysis import _prepare

    root, pdf, db, _, _ = _prepare(tmp_path)
    results = ResultsController(root, settings_provider=lambda: DesktopSettings("sqlite", str(db)))
    render = Mock(wraps=owner.render_pdf_page)
    monkeypatch.setattr(owner, "render_pdf_page", render)
    session = Session(results)
    token = session.request("login", "", {"initials": "QA"})["token"]
    entry, = session.request("queue", token, {})
    opened = session.request("open", token, {"id": entry["id"]})
    assert opened["page"]
    saved = pdf.read_bytes()
    if invalid == "modified":
        pdf.write_bytes(b"X" + saved[1:])
    elif invalid == "deleted":
        pdf.unlink()
    index = 0 if isinstance(invalid, str) else invalid
    with pytest.raises(RequestError if invalid is True else PdfPreviewError):
        session.request("page", token, {"ticket": opened["ticket"], "page": index})
    assert render.call_count == (2 if invalid is not True and invalid == 1 else 1)
    assert not results._review_pages
    pdf.write_bytes(saved)
    calls = render.call_count
    assert session.request("page", token, {"ticket": opened["ticket"], "page": 0}) == opened["page"]
    assert render.call_count == calls + 1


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
