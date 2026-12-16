from dataclasses import asdict
import pytest
from interfaces.webview.desktop import Session, RequestError
from test_session_import import fixture


def session(services):
    app=Session(services.results,services=services)
    token=app.request("login","",{"initials":"XY"})["token"]
    return app,lambda action, args={}, paths=():app.request(action,token,args,paths)


def test_authenticated_workflow_and_rule_display(tmp_path):
    services,pdf=fixture(tmp_path,enabled=False)
    app,call=session(services)
    assert app.request("startup","",{})=={"automatic":False}
    assert not call("overview")["automatic"]
    settings=call("settings")
    assert "VALIDATION" in settings["assays"]["(1111)"]["fields"]
    settings["rule"]["enabled"]=True
    assert not call("saveSettings",settings)["rule"]["enabled"]
    settings=call("settings")
    settings["rule"]["enabled"]=True
    assert call("saveAuto",settings)["rule"]["enabled"]
    with pytest.raises(RequestError):
        call("saveAuto",settings)
    assert app.request("startup","",{})["automatic"]
    assert call("import",{"paths":[str(pdf)]})==[]
    assert call("import",{},[str(pdf)])[0]["automatic"]==1
    data=call("overview")
    assert data["open"]==0 and data["deviceReady"]
    report=call("report",{"id":data["reports"][0]["id"]})
    approval=report["runs"][0]["validation"]
    assert approval["by"]=="XY" and approval["rule"]["field"]=="VALIDATION"
    assert call("changes")==[]
    assert call("duplicates")==[]
    call("logout")
    with pytest.raises(RequestError):
        call("settings")


def test_report_opens_only_bound_case(tmp_path):
    services,pdf=fixture(tmp_path,enabled=False)
    app,call=session(services)
    call("import",{},[str(pdf)])
    data=call("overview")
    detail=call("report",{"id":data["reports"][0]["id"]})
    target=detail["runs"][0]["target"]
    assert call("queue",{"target":target})[0]["assay"]=="Assay A"
    with pytest.raises(RequestError):
        call("queue",{"target":"wrong"})
    config=call("settings")
    config["config"]["sqlite_path"]="foreign"
    with pytest.raises(RequestError):
        call("saveSettings",config)


def test_invalid_auto_option_still_allows_manual_review(tmp_path):
    import json
    services,pdf=fixture(tmp_path)
    path=services.settings.settings_path()
    data=json.loads(path.read_text(encoding="utf-8"))
    data["auto_validation"]["enabled"]="yes"
    path.write_text(json.dumps(data),encoding="utf-8")
    app,call=session(services)
    assert not app.request("startup","",{})["automatic"]
    assert not call("import",{},[str(pdf)])[0]["automatic"]
    assert len(call("queue"))==1
    assert not call("settings")["rule"]["enabled"]
