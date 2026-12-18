"""Views of existing desktop services bound to the current session and store."""
from dataclasses import asdict, replace
from datetime import datetime
from uuid import uuid4

from src.application.api import AutomaticRule
from .review import RequestError


def _time(value):
    try:
        return datetime.fromisoformat(value).astimezone().strftime("%d.%m.%Y %H:%M")
    except (ValueError, TypeError):
        return value


def _validation(record):
    if not record:
        return None
    return {"by":record.operator_initials, "date":_time(record.validated_at_utc),
            "note":record.comment, "rule":record.automatic_rule, "revision":record.revision_id}


class Workspace:
    year_actions = {"yearStart", "yearPoll", "yearNext"}
    tools = {"qcList","qcShow","qcSave","qcClose","qcReopen","qcExport","qcPreview",
             "archiveStart","archivePreview","archiveCommit","archiveRecover","archiveAssign","archiveExcept",
             "diagnoses","diagnosis","diagnosisRetry","diagnosisDraft","diagnosisTest","diagnosisCopy"}
    actions = {"overview", "skippedImports", "import", "watch", "settings", "choosePath", "saveSettings", "saveAuto", "saveProfile", "saveProcessing",
               "saveInventory", "migrate", "report", "openReport", "findReport", "output", "changes",
               "openSource", "findSource", "assign", "testShared", "linkShared", "retry", "duplicates", "duplicate", "discard"}

    def __init__(self, services, initials, active):
        self.s = services
        self.initials = initials
        self.active = active
        self.reports = {}
        self.targets = {}
        self.cases = {}
        self.duplicates = {}
        self.settings_ticket = ""
        self.paths = {}
        self.store = ""
        self.studio = None
        self.statistics = self.archive = self.diagnostics = None
        self.year_scan = self.year_ticket = self.year_batch = None

    def author(self, action, args, selection):
        from .authoring import Studio
        self._bind()
        if self.studio is None:
            self.studio = Studio(self.s.rules)
        if action == "ruleDiagnosis":
            target = self.diagnostics and self.diagnostics.editor
            if not target or target[0] != args.get("id"):
                raise RequestError("Bitte Entwurf in der RuleSuite öffnen.")
            self.diagnostics.editor = None
            return self.studio.open(target[1],target[2],"Kopie aus Diagnose · Felder prüfen und zweite PDF verwenden.")
        if action == "ruleIdentity":
            case = self.cases.get(args.get("id"))
            if not case or not case.draft_path:
                raise RequestError("Zuordnung nicht mehr aktuell.")
            item = self.s.rules.get_identity_editor_context(case.case_id, store_path=self.store,
                expected_identity_token=case.identity_token)
            return self.studio.open(item["draft_path"], item["test_pdf"], item["message"])
        return self.studio.handle(action, args, selection)

    def _bind(self):
        path = self.s.settings.load().sqlite_path
        if self.store != path:
            self.studio = None
            self.statistics = self.archive = self.diagnostics = None
            self.reports.clear()
            self.targets.clear()
            self.cases.clear()
            self.duplicates.clear()
            self.settings_ticket = ""
            self.store = path

    def _overview(self):
        settings = self.s.settings
        results = self.s.results
        ready = results.get_store_status().available
        reports = results.list_recent_reports(limit=None,store_path=self.store) if ready else []
        self.reports = {uuid4().hex:report for report in reports}
        queue = self.s.extraction.list_ingestion_instances()
        config = settings.load()
        device = settings.get_device_inventory()
        selected = config.device_id or device.default_device_id
        valid = next((d for d in device.devices if d.device_id==selected and d.active and not d.incomplete),None)
        return {
            "automatic": settings.automatic_rule().enabled, "watch":config.watch_enabled, "yearPath":config.year_path,
            "interval":settings.get_watch_timing().scan_interval_s, "watchPath":config.watch_input_path,
            "device":valid.display_name if valid else selected, "deviceReady":bool(valid),
            "ready":ready, "changes":self.s.rules.get_identity_case_count(store_path=self.store),
            "open":len(results.list_open_validation_cases(store_path=self.store)) if ready else 0,
            "reports":[{"id":key,"file":r.file_name,"assays":r.assay_names, "devices":r.device_ids,
                        "lots":r.lot_ids,"date":_time(r.latest_created_at),"count":r.run_count,
                        "validation":r.validation_status,"status":r.display_status,
                        "archive":r.archive_status, "available":r.path_available}
                       for key,r in self.reports.items()],
            "imports":[{"file":i.file_name,"source":i.source_kind,"status":i.display_status,
                        "message":i.friendly_message,"date":_time(i.created_at),
                        "report":next((k for k,r in self.reports.items() if i.job_id and r.job_id==i.job_id),"")}
                       for i in sorted(queue,key=lambda r:r.created_at,reverse=True)[:50]]}

    def _report(self, action, args, selection):
        summary = self.reports.get(args["id"])
        if not summary:
            raise RequestError("Bericht veraltet. Bitte aktualisieren.")
        results = self.s.results
        if action == "openReport":
            results.open_report_pdf(summary.report_id,store_path=self.store)
            return {}
        if action == "findReport" and selection:
            results.find_report_pdf(summary.report_id,selection[0],store_path=self.store,context_guard=self.active)
        detail = results.get_report_detail(summary.report_id,store_path=self.store)
        if not detail:
            raise RequestError("Bericht nicht mehr verfügbar.")
        self.targets.clear()
        rows=[]
        for group in detail.assay_groups:
            for run in group.occurrences:
                key=uuid4().hex
                # Bind to the controller's canonical store, just like the queue.
                self.targets[key]=(detail.report_id,run.run_id,run.selection_token,detail.store_path)
                rows.append({"target":key,"name":run.assay_name or group.assay_display_label,
                             "device":run.device_id,"lot":run.lot_id,"revision":run.revision_id,
                             "withoutStatistics":run.without_statistics,"pending":run.reanalysis_pending,"conflict":run.validation_ambiguous,
                             "validation":_validation(run.current_validation),"failure":(
                                 {**run.failure_review, "seen_at": _time(run.failure_review["seen_at"])}
                                 if run.failure_review else None),
                             "history":[_validation(x) for x in run.validation_history],
                             "fields":[{"key":f.field_key,"value":f.value} for f in run.fields]})
        return {"file":detail.file_name,"id":args["id"],"runs":rows,"available":detail.path_available}

    def target_queue(self, review, key):
        self._bind()
        target=self.targets.get(key)
        rows=review.handle("queue",{})
        for k,c in review.entries.items():
            if (c.report_id,c.run_id,c.selection_token,c.store_path)==target:
                return sorted(rows,key=lambda r:r["id"]!=k)
        raise RequestError("Messung nicht mehr offen oder inzwischen geändert. Bitte aktualisieren.")

    def _settings(self):
        self.config = self.s.settings.load()
        self.rule = self.s.settings.automatic_rule()
        self.qc = self.s.settings.get_qc_configuration()
        self.fields = self.s.active_fields()
        self.settings_ticket=uuid4().hex
        self.paths.clear()
        values=asdict(self.config)
        values.pop("operator_initials",None)
        return {"ticket":self.settings_ticket,"config":values,"rule":asdict(self.rule),
                "policies":self.s.settings.assay_processing(self.qc.store_path, self.fields),
                "assays":self.fields, "inventory":self.qc.inventory["snapshot"],
                "profiles":[{"version":p["version_id"],"value":p["snapshot"]} for p in self.qc.profiles],
                "migration":bool(self.qc.legacy_source_sha256),"timing":asdict(self.s.settings.get_watch_timing())}

    def _configure(self,action,args,selection):
        if action=="settings":
            return self._settings()
        settings=self.s.settings
        if (not self.settings_ticket or self.settings_ticket!=args.get("ticket")
                or self.config!=settings.load() or self.rule!=settings.automatic_rule()):
            raise RequestError("Einstellungen geändert. Bitte neu laden.")
        paths=("sqlite_path","watch_input_path","watch_backup_path","year_path")
        if action=="choosePath":
            if args["key"] not in paths:
                raise RequestError("Unzulässiges Ziel.")
            if selection:
                self.paths[args["key"]]=selection[0]
            return {"path":selection[0] if selection else ""}
        if action=="saveAuto":
            rule=AutomaticRule(**args["rule"])
            if rule.enabled and not any({rule.field,"VALIDATION"} <= set(a["fields"])
                                        for a in self.s.active_fields().values()):
                raise RequestError("Keine aktive Regel mit Prüffeld und Gerätestatus gefunden.")
            settings.save(self.config,automatic_rule=rule)
        elif action=="saveSettings":
            data=args["config"]
            data.setdefault("year_path", self.config.year_path)
            for key in paths:
                if data[key] not in {getattr(self.config,key),self.paths.get(key,"")} and data[key]!="":
                    raise RequestError("Pfade bitte über die Dateiauswahl auswählen.")
            if not all(type(data[k]) is bool for k in ("watch_enabled","watch_recursive")):
                raise RequestError("Ungültige Überwachungseinstellung.")
            if data["device_id"] and data["device_id"] not in {
                    d["device_id"] for d in self.qc.inventory["snapshot"]["devices"] if d["active"]}:
                raise RequestError("Gerät ist nicht aktiv.")
            if data["sqlite_path"] != self.store and (self.rule.enabled or data["watch_enabled"]):
                raise RequestError("Vor dem Speicherwechsel bitte Ordnerimport und Automatik ausschalten.")
            new=replace(self.config,**{k:data[k] for k in (*paths,"watch_enabled","watch_recursive",
                                                        "archive_mode","device_id")})
            settings.save(new)
        elif action=="saveInventory":
            settings.save_qc_inventory(self.qc,args["inventory"],self.initials,uuid4().hex)
        elif action=="migrate":
            settings.migrate_qc_devices(self.qc,self.initials,uuid4().hex)
        elif action=="saveProcessing":
            test = args["test"]
            if not self.fields.get(test) or self.fields[test] != self.s.active_fields().get(test):
                raise RequestError("Test geändert. Bitte neu laden.")
            settings.set_assay_processing(self.qc.store_path, test, args["mode"], args["exceptions"],
                expected_version=args["version"], initials=self.initials, request_id=uuid4().hex)
        elif action=="saveProfile":
            settings.save_qc_profile(self.qc,args["profile"],expected_version_id=args["version"],
                                     operator_initials=self.initials,request_id=uuid4().hex)
        return self._settings()

    def _changes(self,action,args,selection):
        rules=self.s.rules
        if action!="changes":
            case=self.cases.get(args["id"])
            if not case:
                raise RequestError("Zuordnung veraltet.")
            binding={"store_path":self.store,"expected_identity_token":case.identity_token}
            if action in ("testShared", "linkShared"):
                index = args["index"]
                if not 0 <= index < len(case.candidates):
                    raise RequestError("Bitte einen Assay auswählen.")
                candidate = case.candidates[index]
                confirmation = None
                if action == "linkShared":
                    confirmation = args.get("token")
                    if not confirmation:
                        raise RequestError("Bitte die Regel zuerst prüfen.")
                result = rules.check_shared_rule(case.case_id, **binding, source_assay_key=candidate.assay_key,
                    expected_rule_sha256=candidate.rule_sha256, confirmation=confirmation)
                if action == "testShared":
                    return result
            elif action=="assign":
                candidate=case.candidates[args["index"]]
                rules.confirm_identity_case(case.case_id,**binding,source_assay_key=candidate.assay_key,
                    expected_rule_sha256=candidate.rule_sha256,initialization=args["method"],assay_name=args["name"])
            elif action=="retry":
                if not case.can_retry:
                    raise RequestError("Noch keine aktivierte Regel vorhanden.")
                rules.retry_identity_case(case.case_id,**binding)
            elif action=="openSource":
                rules.open_identity_pdf(case.case_id,case.sources[args["index"]].source_id,store_path=self.store)
            elif action=="findSource" and selection:
                rules.find_identity_pdf(case.case_id,case.sources[args["index"]].source_id,selection[0],
                                        **binding,context_guard=self.active)
        self.cases={uuid4().hex:c for c in rules.list_identity_case_items(store_path=self.store)}
        return [{"id":k,"name":c.assay_name,"identifier":c.assay_key,"status":c.status,
                 "done":c.completed,"retry":c.can_retry,"draft":bool(c.draft_path),
                 "candidates":[{"name":a.assay_name,"identifier":a.assay_key} for a in c.candidates],
                 "sources":[{"file":s.file_name,"message":s.message,"status":s.status,
                             "available":s.available} for s in c.sources]} for k,c in self.cases.items()]

    def _duplicates(self, action, args):
        results=self.s.results
        if action!="duplicates":
            item=self.duplicates.get(args["id"])
            if not item:
                raise RequestError("Duplikat bitte neu laden.")
            detail=results.get_duplicate_candidate_detail(item.candidate_id,store_path=self.store)
            if not detail or detail.candidate.status!="pending":
                raise RequestError("Duplikat bereits bearbeitet.")
            if action=="duplicate":
                return [asdict(f) for f in detail.field_comparison]
            results.discard_duplicate_candidate(item.candidate_id,decided_by=self.initials,
                                               note=args.get("note",""),store_path=self.store)
        self.duplicates={uuid4().hex:c for c in results.list_duplicate_candidates(store_path=self.store)}
        return [{"id":k,"name":c.assay_name,"device":c.device_id,"date":_time(c.detected_at)}
                for k,c in self.duplicates.items()]

    def _year(self, action, args):
        if action == "yearStart":
            from concurrent.futures import ThreadPoolExecutor
            if self.year_scan and not self.year_scan.done():
                return dict(ticket=self.year_ticket, pending=True)
            self.year_batch = None
            self.year_ticket = uuid4().hex
            pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ARE-Jahresquelle")
            self.year_scan = pool.submit(self.s.year_proposal, verify_files=args.get("verifyFiles") is True)
            pool.shutdown(wait=False)
            return dict(ticket=self.year_ticket, pending=True)
        if not self.year_ticket or args.get("ticket") != self.year_ticket or not self.active():
            raise RequestError("Jahresauswahl abgelaufen.")
        if action == "yearPoll" and self.year_scan:
            if not self.year_scan.done():
                return dict(ticket=self.year_ticket, pending=True)
            try:
                batch = self.year_scan.result()
            except (OSError, ValueError, RuntimeError) as exc:
                raise RequestError(f"Prüfung nicht möglich: {exc}") from exc
            if batch.settings != self.s.settings.load():
                raise RequestError("Einstellungen geändert.")
            self.year_batch = batch
            restored = batch.restore(self.initials)
            return dict(ticket=self.year_ticket, rows=batch.rows, problems=batch.problems, restored=restored,
                        allowed=batch.rule.enabled, rule=f"{batch.rule.field} = {batch.rule.expected}")
        if action == "yearNext" and self.year_batch:
            try:
                if "begin" in args:
                    self.year_batch.begin(args["begin"], args["automatic"])
                if args["key"] not in self.year_batch.remaining:
                    raise RequestError("Datei nicht ausgewählt. Bitte neu prüfen.")
                return self.year_batch.process_selected(args["key"], self.initials, automatic=args["automatic"],
                                               active=self.active)
            except (OSError, ValueError, RuntimeError) as exc:
                if (not self.active() or self.year_batch.settings != self.s.settings.load()
                        or self.year_batch.rule != self.s.settings.automatic_rule()):
                    raise RequestError("Importkontext geändert.") from exc
                return dict(status="problem", automatic=0, note=str(exc))
        raise RequestError("Jahresquelle neu prüfen.")

    def handle(self,action,args,selection):
        self._bind()
        if action in self.year_actions:
            return self._year(action,args)
        if action in self.tools:
            if action.startswith("qc"):
                from .statistics import Statistics
                self.statistics = self.statistics or Statistics(self.s.results, self.initials, self.targets)
                return self.statistics.handle(action, args, selection)
            if action.startswith("archive"):
                from .archive import Archive
                self.archive = self.archive or Archive(self)
                return self.archive.handle(action, args, selection)
            from .diagnostics import Diagnostics
            self.diagnostics = self.diagnostics or Diagnostics(self.s)
            return self.diagnostics.handle(action, args)
        if action=="skippedImports":
            return self.s.results.list_skipped_imports(store_path=self.store)
        if action=="overview":
            return self._overview()
        if action in ("import","watch"):
            if action=="import" and not selection:
                return []
            return self.s.import_for_session(self.initials,active=self.active,
                                             paths=selection if action=="import" else None)
        if action=="output":
            self.s.settings.open_output_folder()
            return {}
        if action in ("openReport","findReport","report"):
            return self._report(action,args,selection)
        if action in ("changes","assign","testShared","linkShared","openSource","findSource","retry"):
            return self._changes(action,args,selection)
        if action in ("duplicates","duplicate","discard"):
            return self._duplicates(action,args)
        return self._configure(action,args,selection)
