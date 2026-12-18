"""Local UI integration fixture. All rules, PDFs and writes live in a new temporary directory."""
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from interfaces.webview.desktop import Session
from src.application.api import create_desktop_services
from src.jobcontroller.api import submit


def report(path, name, key, plate, time, lot, date="16.12.2026", actual=109):
    import fitz

    with fitz.open() as pdf:
        page = pdf.new_page()
        ink = (.12, .17, .24)
        muted = (.28, .34, .41)

        def put(x, y, value, size=10, bold=False, color=ink):
            page.insert_text((x, y), value, fontname="hebo" if bold else "helv", fontsize=size, color=color)

        def rule(y):
            page.draw_line((32, y), (563, y), color=(.78, .82, .86), width=.7)

        put(32, 38, "ANALYZER    /    TESTBERICHT", 9, True, muted)
        put(490, 38, "Seite 1 von 2", 9, color=muted)
        rule(51)
        put(32, 83, name, 18, True)
        put(404, 82, "Validationskriterien erfüllt", 11, True)
        put(32, 117, "Plattenname:", color=muted)
        put(116, 117, plate, 11)
        put(327, 117, "Zeit:", color=muted)
        put(408, 117, time, 11)
        put(32, 140, "Anwender:", color=muted)
        put(116, 140, "Demo", 11)
        put(327, 140, "Datum:", color=muted)
        put(408, 140, date, 11)
        put(32, 163, "Test:", color=muted)
        put(116, 163, f"C:\\Analyzer\\Assays\\{name}.asy {key}", 10)
        rule(186)
        put(32, 215, "Reagenzien und Kontrollen", 13, True)
        rows = [
            ("Reagenz", "Charge", "Verfall", "Sollwert", "Bereich"),
            ("Kit", lot, "270826", "", ""),
            ("EU Sample Buffer", "", "270826", "", ""),
            (name+" S1", "0013010595", "270826", "1,690 O.D.", ">0,700 O.D."),
            (name+" S2", "0013020595", "270826", "0,305 O.D.", ">0,140 O.D."),
            (name+" S3", "0013030595", "270826", "0,044 O.D.", ""),
            (name+" PCQ1", "0013040595", "270826", "110 RU/ml", "77-143 RU/ml"),
            (name+" NCQ1", "0013080605", "270826", "2 RU/ml", "0-15 RU/ml"),
            ("EU Conjugate IgG", "3106520560", "", "", ""),
            ("EU Substrate", "6006510574", "", "", ""),
            ("EU Stop Solution", "7006510511", "", "", ""),
        ]
        for n, row in enumerate(rows):
            y = 247 + n*24
            if n == 0:
                page.draw_rect((32, y-16, 563, y+7), color=None, fill=(.93,.95,.97))
            for x, val in zip((38,217,310,388,475), row):
                if val:
                    put(x,y,val,9 if not n else 10,not n)
            rule(y+8)
        put(32, 535, "Validierungskriterien", 13, True)
        for n, (target, observed) in enumerate([("S1 > S2 > S3", "2,262 > 0,409 > 0,060"),
                                                 ("S1 > 0,700", "2,262 > 0,700"), ("S2 > 0,140", "0,409 > 0,140")]):
            put(38, 566+n*24, target)
            put(310, 566+n*24, observed)
            rule(574+n*24)
        put(32, 803, "Synthetische Daten    /    Kein Patientenbericht", 9, color=muted)
        page = pdf.new_page()
        put(32, 38, "ANALYZER    /    TESTBERICHT", 9, True, muted)
        put(490, 38, "Seite 2 von 2", 9, color=muted)
        rule(51)
        put(32, 83, "Kombinierter Bericht", 16, True)
        for i, line in enumerate(("S1 1,690", "S2 0,305", "S3 0,044", f"PCQ1 {actual} +", "NCQ1 2 -", "Alternative 108")):
            put(32, 125+i*26, line)
        pdf.save(path)


def prepare(root, *, desktop=False):
    rules = root / "rules"
    rules.mkdir()
    template = json.loads((Path(__file__).resolve().parents[1]/"rules"/"Anti-MPO IgG.json").read_text(encoding="utf-8"))
    catalog = []
    assays = ["Anti-MPO IgG", "Anti-PR3-hn-hr IgG", "Anti-Nucleosomes IgG", "Anti-Centromeres IgG", "Anti-TPO IgG"]
    db = root / "test.sqlite"
    if desktop:
        from src.application.api import DesktopSettings
        services=create_desktop_services(root)
        services.settings.save(DesktopSettings("sqlite",str(db),device_id="Analyzer 01"))
        services.settings.save_qc_inventory(services.settings.get_qc_configuration(),
            {"default_device_id":"Analyzer 01","devices":[{"device_id":"Analyzer 01",
                "display_name":"Analyzer 01","serial_number":"DEMO-01"}]},"QA","inventory")
    for i, name in enumerate(assays):
        key = f"({9000+i})"
        filename = f"rule{i}.json"
        template.update(assay_name=name, assay_key=key)
        (rules/filename).write_text(json.dumps(template), encoding="utf-8")
        catalog.append({"assay_key":key,"ruleset_file":filename})
    (rules/"index.json").write_text(json.dumps({"assays":catalog}), encoding="utf-8")
    for i in reversed(range(len(assays))):
        plate = "20261216_" + ["MPO", "PR3", "Nucl", "CenPB", "TPO"][i]
        pdf = root / f"{plate}.pdf"
        report(pdf, assays[i], catalog[i]["assay_key"], plate, f"{14-i}:24:08", f"E26082{7-i}CC")
        if desktop:
            if i:
                status,=services.import_for_session("QA",active=lambda:True,paths=[str(pdf)])
                assert status["status"]=="DONE",status
            continue
        result = submit(str(pdf), str(root), sqlite_path=str(db), device_id="Analyzer 01")
        assert result.status == "DONE", result.details
    if desktop:
        return
    for i in range(len(assays)):
        path = rules / f"rule{i}.json"
        active = json.loads(path.read_text(encoding="utf-8"))
        for field in active["extract_rules"]["fields"]:
            if field["key"] == "PCQ1_IST":
                field["regex"] = r"Alternative (\d+)"
        path.write_text(json.dumps(active), encoding="utf-8")
    (root/"storage").mkdir(exist_ok=True)
    (root/"storage"/"desktop_settings.json").write_text(json.dumps({"sqlite_path":str(db)}), encoding="utf-8")


def operations(root):
    from dataclasses import replace
    from test_qualitycontrol_profiles_lots import profile_payload

    s = create_desktop_services(root)
    incoming = root / "Result"
    incoming.mkdir()
    s.settings.save(replace(s.settings.load(), watch_input_path=str(incoming), archive_mode="monthly"))
    profile = profile_payload()
    profile.update(name="MPO · Verlauf", assay_key="(9000)", unit="RU/ml", device_id="Analyzer 01",
        measurement_date_field="DATUM", measurement_date_format="%d.%m.%Y", numeric_grammar="decimal_comma",
        measurement_time_field="ZEIT", measurement_time_format="%H:%M:%S",
        controls=[dict(control_id=k, name=k, fields=dict(IST=k+"_IST", SOLL=k+"_SOLL", MIN=k+"_MINIMUM",
            MAX=k+"_MAXIMUM"), unit_field="") for k in ("PCQ1","NCQ1")])
    s.settings.save_qc_profile(s.settings.get_qc_configuration(),profile,expected_version_id=0,
                               operator_initials="QA",request_id="profile1")
    for day, y in enumerate([106,109,113,111,105,117,112,119,108,111,112,110],1):
        plate = f"202612{day:02d}_MPO"
        pdf = incoming / (plate+".pdf")
        report(pdf,"Anti-MPO IgG","(9000)",plate,"14:15:01","E260827CC" if day<12 else "E261222CC",
               date=f"{day:02d}.12.2026",actual=y)
        (incoming/(plate+".res")).write_bytes(b"synthetic archive"+bytes([day]))
        item,=s.import_for_session("QA",active=lambda:True,paths=[str(pdf)])
        assert item["status"]=="DONE",item
    store=s.settings.load().sqlite_path
    for case in s.results.list_open_validation_cases(store_path=store):
        if case.assay_key=="(9000)" and "20261207" not in case.file_name:
            s.results.validate_report_run(case.report_id,case.run_id,"QA",
                expected_selection_token=case.selection_token, store_path=store)
    current = next(r for r in s.results.list_qc_lots() if r.kit_lot=="E260827CC")
    s.results.save_qc_lot(s.results.get_qc_lot_detail(current),
        {"PCQ1":{"kind":"manual","value":"4"}},operator_initials="QA",request_id="open1")
    bad = incoming / "Unbekannter_Test.pdf"
    report(bad,"Unbekannter Test","(1234)","20261214_Test","14:03:00","E260827CC")
    s.import_for_session("QA",active=lambda:True,paths=[str(bad)])


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="are-ui-") as folder:
        root = Path(folder)
        desktop="--desktop" in sys.argv
        if "--failure" in sys.argv:
            from test_session_import import fixture
            app, pdf = fixture(root, enabled=False, statuses=("Validationskriterien nicht erfüllt",))
            app.import_for_session("QA", active=lambda: True, paths=[str(pdf)])
        else:
            prepare(root,desktop=desktop)
        if "--operations" in sys.argv:
            operations(root)
        services=create_desktop_services(root)
        session = Session(services.results,services=services if desktop else None)
        studio_loads = 0
        for line in sys.stdin:
            action = json.loads(line).get("action")
            if desktop and action in ("import","rulePdf","ruleDiscover","ruleSecondaryPdf"):
                selected = root / "20261216_MPO.pdf"
                if action == "rulePdf":
                    studio_loads += 1
                if action == "ruleSecondaryPdf" or (action == "rulePdf" and studio_loads == 2):
                    key = "(9000)" if action == "ruleSecondaryPdf" else "(26e3)"
                    selected = root / ("Zweitbericht.pdf" if action == "ruleSecondaryPdf" else "Neue_Kennung.pdf")
                    if not selected.exists():
                        report(selected, "Anti-MPO IgG", key, "20261217_MPO", "10:20:30", "E260827CC", "17.12.2026")
                line=json.dumps({**json.loads(line),"selection":[str(selected)]})
            print(session.reply(line), flush=True)
        # sqlite3 connections may be in reference cycles; release before Windows cleanup.
        import gc
        gc.collect()
