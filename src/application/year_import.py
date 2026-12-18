"""Annual read-only import. Keep file handles and selections on the native side."""
from __future__ import annotations

import json
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from src.ingestion.api import guard_year_source, inspect_year, list_import_records, year_source
from src.jobcontroller.api import verify_completed_job
from src.jobqueue.api import get_job, year_source_label
from .session_import import _device, import_for_session
from .presentation import friendly_processing_message


def validate_year_settings(root, settings):
    from .errors import SettingsValidationError
    try:
        year = Path(settings.year_path).resolve()
        guard_year_source(root, year)
        if Path(settings.sqlite_path).resolve().is_relative_to(year) or Path(root).resolve().is_relative_to(year):
            raise ValueError("Jahresquelle und Arbeitsdaten müssen getrennt bleiben.")
        if settings.watch_enabled:
            watch = Path(settings.watch_input_path).resolve()
            backup = Path(settings.watch_backup_path).resolve()
            if (watch.is_relative_to(year) or (settings.watch_recursive and year.is_relative_to(watch))
                    or (settings.archive_mode != "monthly" and settings.watch_backup_path
                        and (backup.is_relative_to(year) or year.is_relative_to(backup)))):
                raise ValueError("Jahresquelle und Überwachung oder Backup überschneiden sich.")
    except (OSError, ValueError, RuntimeError) as exc:
        raise SettingsValidationError(str(exc)) from exc


class YearProposal:
    def __init__(self, services, *, verify_files=False):
        self.verify_files = verify_files
        self.services = services
        self.settings = settings = services.settings.load()
        self.rule = services.settings.automatic_rule()
        self.device = _device(settings, services.settings.get_device_inventory())
        self.root = services.extraction.project_root
        self.rows, self.files = [], {}
        self.remaining = set()
        self.automatic = None
        self.problems = []
        if not settings.year_path:
            return
        if not self.device:
            raise ValueError("Für den Monatsimport bitte ein vollständiges aktives Gerät wählen.")
        self.source = year_source_label(settings.sqlite_path, self.device, settings.year_path)
        files, self.problems = inspect_year(settings.year_path)
        records = defaultdict(list)
        for record in list_import_records(self.root):
            records[Path(record.original_path)].append(record)
        for item in files:
            state, reason = self._classify(item, records[item.path])
            key = uuid4().hex
            selectable = state in ("new", "resume")
            if selectable:
                self.files[key] = item
            self.rows.append(dict(key=key, month=item.month, file=item.path.name, res=item.in_res,
                                  path=str(item.path.relative_to(settings.year_path)), state=state,
                                  identity=sha256(repr((self.source, item.path, item.fingerprint)).encode()).hexdigest(),
                                  note=reason, selected=item.selected and selectable, selectable=selectable))

    def _receipt(self, job, digest):
        return verify_completed_job(self.root, job.job_id, expected_sha256=digest, expected_pdf_path=job.pdf_path,
                                    store_path=self.settings.sqlite_path, device_id=self.device,
                                    include_outputs=True)

    def _classify(self, item, records):
        if item.problem:
            return "problem", item.problem
        if not records:
            return "new", ""
        if len(records) != 1:
            return "problem", "Mehrere Importnachweise. Bitte Herkunft prüfen."
        record, = records
        if item.fingerprint[2:] != (record.file_size, record.file_mtime_ns):
            return "problem", "Datei nach dem Import geändert. Original und neue Fassung vergleichen."
        job = get_job(self.root, record.processing_job_id)
        if job and job.content_sha256 == record.content_sha256 and Path(job.pdf_path) == item.path:
            if job.status == "DONE":
                check = self._receipt(job, record.content_sha256)
                if check.get("missing_sections"):
                    return "problem", "Teilbericht nicht importiert. Diagnose öffnen."
                if check["complete"]:
                    if check.get("duplicate_pending"):
                        return "problem", "Doppeltes Ergebnis in der Diagnose prüfen."
                    if self.verify_files:
                        try:
                            with year_source(item) as current:
                                if current != record.content_sha256:
                                    return "problem", "PDF-Inhalt geändert. Original und neue Fassung vergleichen."
                        except (OSError, RuntimeError, ValueError):
                            return "problem", "PDF nicht prüfbar. Zugriff und Synchronisierung prüfen."
                        return "known", "Verarbeitet · Inhalt geprüft"
                    return "known", "Importnachweis vorhanden · Inhalt über „Neu prüfen“ abgleichen"
            if job.status == "FAILED":
                return "problem", friendly_processing_message(job.last_error) or "Fehler – Diagnose öffnen."
            if job.status == "PENDING" and job.source == self.source and record.source_kind == "manual":
                return "resume", "Fortsetzen ohne automatische Freigabe"
        return "problem", "Auftrag offen oder Nachweis unpassend. Gerät und Datenbank prüfen."

    def restore(self, initials):
        # Advisory selection only: never store PDF names, authorization or automation.
        label = sha256(repr((self.source, initials)).encode()).hexdigest()
        self.checkpoint = self.root / "storage" / "monthly-import" / (label + ".json")
        if not self.checkpoint.is_file():
            return 0
        saved = json.loads(self.checkpoint.read_text(encoding="utf-8"))
        if not isinstance(saved, list) or not all(isinstance(item, str) for item in saved):
            raise ValueError("Gespeicherte Monatsauswahl ist nicht lesbar.")
        if not saved:
            return 0
        identities = set(saved)
        for row in self.rows:
            row["selected"] = row["selectable"] and row["identity"] in identities
        if not identities.issubset({r["identity"] for r in self.rows}):
            self.problems.append("Dateien der früheren Auswahl fehlen oder wurden geändert. Bitte einzeln prüfen.")
        return len(saved)

    def _checkpoint(self, keys):
        if not getattr(self, "checkpoint", None):
            return
        selected = [r["identity"] for r in self.rows if r["key"] in keys]
        self.checkpoint.parent.mkdir(exist_ok=True, parents=True)
        temporary = self.checkpoint.with_suffix(f".{uuid4().hex}.tmp")
        temporary.write_text(json.dumps(selected), encoding="utf-8")
        temporary.replace(self.checkpoint)

    def process_selected(self, key, initials, *, automatic, active):
        if key not in self.remaining or self.automatic != automatic:
            raise ValueError("Datei nicht ausgewählt. Bitte neu prüfen.")
        outcome = self.process(key, initials, automatic=automatic, active=active)
        if not self.remaining:
            self._checkpoint(set())
        return outcome

    def begin(self, keys, automatic):
        if (self.remaining or type(automatic) is not bool or automatic and not self.rule.enabled
                or not isinstance(keys, list) or not keys or len(keys) > len(self.files)
                or not all(isinstance(k, str) and k in self.files for k in keys)
                or len(set(keys)) != len(keys)):
            raise ValueError("Monatsauswahl aktualisieren.")
        self._checkpoint(set(keys))
        self.remaining = set(keys)
        self.automatic = automatic

    def process(self, key, initials, *, automatic, active):
        if (type(automatic) is not bool or automatic and not self.rule.enabled
                or self.automatic is not None and self.automatic != automatic
                or not active() or not initials.strip() or self.settings != self.services.settings.load()
                or self.rule != self.services.settings.automatic_rule()
                or self.device != _device(self.settings, self.services.settings.get_device_inventory())):
            raise ValueError("Importkontext geändert. Bitte neu prüfen.")
        if self.remaining:
            if key not in self.remaining:
                raise ValueError("Datei nicht ausgewählt.")
            self.remaining.remove(key)
        item = self.files.pop(key, None)
        if item is None:
            raise ValueError("Dateiauswahl nicht mehr aktuell.")
        self.automatic = automatic
        with year_source(item) as digest:
            job = get_job(self.root, digest[:16])
            if job:
                if job.content_sha256 != digest:
                    raise ValueError("Auftragskennung nicht eindeutig. Bitte Diagnose prüfen.")
                if job.status == "DONE":
                    receipt = self._receipt(job, digest)
                    if receipt.get("missing_sections"):
                        raise ValueError("Teilbericht nicht importiert. Diagnose öffnen.")
                    if receipt["complete"] and not receipt.get("duplicate_pending"):
                        return dict(file=item.path.name, status="skipped", automatic=0, note="Inhalt bereits importiert.")
                if job.status != "PENDING" or job.source != self.source or Path(job.pdf_path) != item.path:
                    raise ValueError("Vorhandener Auftrag. Gerät, Quelle und Diagnose prüfen.")
            result, = import_for_session(self.services, initials, active=active, paths=[str(item.path)],
                                         annual=self, resume=bool(job))
            if result["status"] in {"DONE", "skipped"}:
                job = get_job(self.root, digest[:16])
                receipt = self._receipt(job, digest) if job else {}
                if receipt.get("missing_sections"):
                    result.update(status="problem", note="Teilbericht nicht importiert. Diagnose öffnen.")
                elif not receipt.get("complete") or receipt.get("duplicate_pending"):
                    result.update(status="problem", note="Nachweis fehlt oder Duplikat. Ergebnisse prüfen.")
            return result
