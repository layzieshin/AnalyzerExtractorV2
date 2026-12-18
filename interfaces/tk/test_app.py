from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import uuid
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from interfaces.common.queue_worker import QueueWorkerConfig, process_next_pending
from src.assaycandidate.api import (
    annotate_assay_candidates,
    find_assay_candidates,
    load_known_assay_keys,
)
from src.dbwriter.api import discard_duplicate_candidate, list_duplicate_candidates
from src.application.api import DesktopSettings, ResultsController
from src.jobqueue.api import enqueue_pdf_job, list_jobs
from src.processing.api import retry_failed
from src.ruleresolver.api import resolve_ruleset, validate_rules_integrity
from src.rulesuite.api import create_draft_from_template_if_missing, list_rulesets
from src.runtime.api import list_devices, load_runtime_config, resolve_app_root
from src.resultstore.api import (
    get_result_store_status,
    list_result_assays,
    list_result_charges,
    list_result_runs,
)
from src.testui.api import (
    REWORK_FILTER_LABELS,
    build_assay_filter_choices,
    build_rework_items,
    build_result_column_catalog,
    build_result_display_context,
    default_result_columns,
    filter_rework_items,
    format_device_choice,
    format_duplicate_candidate_summary,
    format_extractor_file_row,
    format_queue_job_row,
    format_result_run_detail,
    format_result_run_row,
    format_rework_context_text,
    format_rework_item_detail,
    format_rework_item_summary,
    format_runtime_options_summary,
    format_validation_status,
    merge_file_rows_with_queue,
    normalize_file_row_key,
    normalize_visible_result_columns,
    preferred_rework_dump_path,
    resolve_rework_context_source,
)

from .scroll_helpers import TreeviewSorter, create_scrollable_treeview
from .watch_scan import InAppWatchScanner, list_watch_pdf_paths

BASE_SECTION_KEYS = ("EXTRACTOR", "OPTIONS", "RULE SUITE", "LOGS", "DUPLIKATE", "DATENBANK")
ADMIN_SECTION_KEY = "ADMIN"
SECTION_KEYS = BASE_SECTION_KEYS + (ADMIN_SECTION_KEY,)


def _env_flag_enabled(name: str) -> bool:
    flag = os.environ.get(name, "").strip().lower()
    return flag in {"1", "true", "yes"}


def resolve_visible_section_keys() -> tuple[str, ...]:
    if _env_flag_enabled("ARE_SHOW_ADMIN"):
        return BASE_SECTION_KEYS + (ADMIN_SECTION_KEY,)
    return BASE_SECTION_KEYS


def legacy_ui_enabled() -> bool:
    return _env_flag_enabled("ARE_LEGACY_UI")


REWORK_CANDIDATE_STATUS_LABELS = {
    "known": "bekannt",
    "unknown": "unbekannt",
    "unchecked": "ungeprüft",
}

class TestApp(tk.Tk):
    """Production-shaped test shell; long-running process control is out of scope."""

    __test__ = False

    def __init__(self, project_root: str | Path | None = None) -> None:
        super().__init__()
        root = Path(project_root) if project_root is not None else resolve_app_root()
        self.project_root = root.resolve()
        self.title("AREV2 Test-App")
        self.geometry("1240x820")

        cfg = load_runtime_config(self.project_root)
        self.var_output_mode = tk.StringVar(value=cfg.output_mode)
        self.var_sqlite_path = tk.StringVar(value=cfg.sqlite_path or "")
        self.var_watch_dir = tk.StringVar(value=cfg.watch_dir or str(self.project_root / "input" / "watch"))
        self.var_device_choice = tk.StringVar(value="")
        self.var_duplicate_status = tk.StringVar(value="pending")
        self.var_auto_watch_status = tk.StringVar(value="Auto-Suche: inaktiv")
        self.var_auto_watch_last_scan = tk.StringVar(value="Letzter Scan: -")
        self.var_auto_watch_found = tk.StringVar(value="Neue PDFs: -")
        self.var_watch_recursive = tk.BooleanVar(value=False)
        self.var_status = tk.StringVar(value="Bereit.")
        self.var_technical_status = tk.StringVar(value="idle")
        self._auto_watch_interval_s = max(0.5, float(cfg.scan_interval_s or 3.0))
        self._auto_watch_stable_window_s = float(cfg.watch_stable_window_s)
        self._queue_processing_ttl_s = float(cfg.queue_processing_ttl_s)
        self._queue_claim_lock_ttl_s = float(cfg.queue_claim_lock_ttl_s)
        self._queue_max_attempts = int(cfg.queue_max_attempts)
        self._pipeline_lock_ttl_s = float(cfg.pipeline_lock_ttl_s)
        self._sqlite_busy_timeout_ms = int(cfg.sqlite_busy_timeout_ms)
        self._sqlite_retry_count = int(cfg.sqlite_retry_count)
        self._sqlite_retry_sleep_s = float(cfg.sqlite_retry_sleep_s)
        self._auto_watch_active = False
        self._auto_watch_after_id: str | None = None
        self._auto_watch_scanner = InAppWatchScanner()
        self._auto_watch_last_warning = ""
        self._auto_watch_suppressed_paths: set[str] = set()
        self._device_choice_to_id: dict[str, str] = {}
        self._watch_rows: dict[str, dict[str, str]] = {}
        self._duplicate_details: dict[int, dict[str, object]] = {}
        self._rework_items: dict[str, dict[str, object]] = {}
        self._rework_items_all: list[dict[str, object]] = []
        self._rework_candidates_by_id: dict[str, dict[str, str]] = {}
        self.var_rework_filter = tk.StringVar(value="Alle")
        self.var_db_assay = tk.StringVar(value="")
        self.var_db_charge = tk.StringVar(value="")
        self.var_db_status = tk.StringVar(value="Datenbank noch nicht geladen.")
        self._db_runs: list[dict[str, object]] = []
        self._db_runs_by_id: dict[str, dict[str, object]] = {}
        self._db_visible_columns: list[str] = default_result_columns()
        self._db_column_catalog: dict[str, str] = {}
        self._db_assay_choices: list[dict[str, str]] = []
        self._db_display_context: dict[str, object] = {"assay_labels": {}, "payload_labels": {}}
        self._db_rulesets: list[dict[str, object]] = []
        self._tree_db_sorter: TreeviewSorter | None = None
        self._admin_enabled = os.environ.get("ARE_SHOW_ADMIN", "").strip().lower() in {"1", "true", "yes"}
        self._busy = False
        self._extraction_running = False
        self._stop_extraction_event = threading.Event()
        self._action_buttons: list[tk.Button] = []

        self._build_ui()
        self._refresh_devices()
        self._refresh_options_summary()
        self.refresh_queue()
        self.protocol("WM_DELETE_WINDOW", self.close_app)

    def _build_ui(self) -> None:
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=10, pady=10)

        self._tabs: dict[str, tk.Frame] = {}
        for key in resolve_visible_section_keys():
            frame = tk.Frame(self.notebook)
            self._tabs[key] = frame
            self.notebook.add(frame, text=key)

        self._build_extractor_tab(self._tabs["EXTRACTOR"])
        self._build_options_tab(self._tabs["OPTIONS"])
        self._build_rule_suite_tab(self._tabs["RULE SUITE"])
        self._build_logs_tab(self._tabs["LOGS"])
        self._build_duplicates_tab(self._tabs["DUPLIKATE"])
        self._build_database_tab(self._tabs["DATENBANK"])
        if self._admin_enabled:
            self._build_admin_tab(self._tabs[ADMIN_SECTION_KEY])

        status = tk.Frame(self)
        status.pack(fill="x", padx=10, pady=(0, 10))
        tk.Label(status, textvariable=self.var_status, anchor="w").pack(side="left", fill="x", expand=True)
        self.progress = ttk.Progressbar(status, mode="determinate", length=180)
        self.progress.pack(side="left", padx=(8, 12))
        tk.Label(status, textvariable=self.var_technical_status, anchor="e", width=28).pack(side="right")

    def _build_extractor_tab(self, parent: tk.Frame) -> None:
        controls = tk.Frame(parent)
        controls.pack(fill="x", padx=8, pady=8)
        self.btn_scan_watch = tk.Button(controls, text="Ergebnisse suchen", command=self.scan_watch_dir)
        self.btn_scan_watch.pack(side="left")
        self.btn_pick_files = tk.Button(controls, text="Dateien hinzufügen", command=self.pick_manual_files)
        self.btn_pick_files.pack(side="left", padx=(6, 0))
        self.btn_start_extraction = tk.Button(controls, text="Extraktion starten", command=self.start_extraction)
        self.btn_start_extraction.pack(side="left", padx=(6, 0))
        self.btn_stop_extraction = tk.Button(
            controls,
            text="Extraktion stoppen",
            command=self.stop_extraction,
            state=tk.DISABLED,
        )
        self.btn_stop_extraction.pack(side="left", padx=(6, 0))
        self.btn_retry_failed = tk.Button(
            controls,
            text="Fehler erneut verarbeiten",
            command=self.retry_selected_failed_jobs,
        )
        self.btn_retry_failed.pack(side="left", padx=(6, 0))
        self.btn_refresh_queue = tk.Button(controls, text="Aktualisieren", command=self.refresh_queue)
        self.btn_refresh_queue.pack(side="left", padx=(6, 0))
        self.btn_auto_watch_start = tk.Button(controls, text="Automatische Suche starten", command=self.start_auto_watch)
        self.btn_auto_watch_start.pack(side="left", padx=(18, 0))
        self.btn_auto_watch_stop = tk.Button(controls, text="Automatische Suche stoppen", command=self.stop_auto_watch)
        self.btn_auto_watch_stop.pack(side="left", padx=(6, 0))
        tk.Checkbutton(controls, text="Unterordner einbeziehen", variable=self.var_watch_recursive).pack(
            side="left", padx=(12, 0)
        )
        self._action_buttons.extend(
            [
                self.btn_scan_watch,
                self.btn_pick_files,
                self.btn_start_extraction,
                self.btn_retry_failed,
                self.btn_refresh_queue,
            ]
        )

        auto_status = tk.Frame(parent)
        auto_status.pack(fill="x", padx=8, pady=(0, 6))
        tk.Label(auto_status, textvariable=self.var_auto_watch_status, anchor="w", width=26).pack(side="left")
        tk.Label(auto_status, textvariable=self.var_auto_watch_last_scan, anchor="w", width=26).pack(side="left")
        tk.Label(auto_status, textvariable=self.var_auto_watch_found, anchor="w").pack(side="left", fill="x", expand=True)

        self.tree_files, files_frame = create_scrollable_treeview(
            parent,
            columns=("file", "source", "queue_status", "device_id", "last_error", "action", "path", "job_id"),
            show="headings",
            height=16,
        )
        file_headings = {
            "file": "Datei",
            "source": "Herkunft",
            "queue_status": "Status",
            "device_id": "Geraet",
            "last_error": "Letzter Fehler",
            "action": "Verarbeitung",
            "path": "Pfad",
            "job_id": "Job-ID",
        }
        for col, title, width in (
            ("file", "Datei", 190),
            ("source", "Herkunft", 150),
            ("queue_status", "Status", 110),
            ("device_id", "Geraet", 120),
            ("last_error", "Letzter Fehler", 200),
            ("action", "Verarbeitung", 170),
            ("path", "Pfad", 360),
            ("job_id", "Job-ID", 140),
        ):
            self.tree_files.column(col, width=width, anchor="w")
        self._tree_files_sorter = TreeviewSorter(self.tree_files)
        self._tree_files_sorter.attach(file_headings)
        files_frame.pack(fill="both", expand=True, padx=8, pady=(0, 8))

    def _build_options_tab(self, parent: tk.Frame) -> None:
        form = tk.LabelFrame(parent, text="Testkonfiguration")
        form.pack(fill="x", padx=8, pady=8)
        form.columnconfigure(1, weight=1)

        tk.Label(form, text="Output-Modus").grid(row=0, column=0, sticky="w", padx=6, pady=(8, 4))
        ttk.Combobox(
            form,
            textvariable=self.var_output_mode,
            values=("sqlite",),
            state="readonly",
            width=12,
        ).grid(row=0, column=1, sticky="w", padx=6, pady=(8, 4))

        tk.Label(form, text="SQLite-Pfad").grid(row=1, column=0, sticky="w", padx=6, pady=4)
        tk.Entry(form, textvariable=self.var_sqlite_path).grid(row=1, column=1, sticky="we", padx=6, pady=4)

        tk.Label(form, text="Watch-Ordner").grid(row=2, column=0, sticky="w", padx=6, pady=4)
        tk.Entry(form, textvariable=self.var_watch_dir).grid(row=2, column=1, sticky="we", padx=6, pady=4)
        tk.Button(form, text="Ordner", command=self.pick_watch_dir).grid(row=2, column=2, sticky="w", padx=6, pady=4)

        tk.Label(form, text="Geraet").grid(row=3, column=0, sticky="w", padx=6, pady=4)
        self.cmb_devices = ttk.Combobox(form, textvariable=self.var_device_choice, state="readonly", width=34)
        self.cmb_devices.grid(row=3, column=1, sticky="w", padx=6, pady=4)
        tk.Button(form, text="Neu laden", command=self._refresh_devices).grid(row=3, column=2, sticky="w", padx=6, pady=4)

        tk.Button(form, text="Anzeigen", command=self._refresh_options_summary).grid(
            row=4, column=1, sticky="w", padx=6, pady=(4, 8)
        )

        self.txt_options = tk.Text(parent, height=8, wrap="word")
        self.txt_options.pack(fill="x", padx=8, pady=(0, 8))
        self.txt_options.configure(state="disabled")

    def _build_rule_suite_tab(self, parent: tk.Frame) -> None:
        controls = tk.Frame(parent)
        controls.pack(fill="x", padx=8, pady=8)
        tk.Button(controls, text="Nacharbeit aktualisieren", command=self.refresh_rework_items).pack(side="left")
        tk.Button(controls, text="Kontext anzeigen", command=self.show_rework_context).pack(side="left", padx=(6, 0))
        tk.Button(controls, text="Rule Editor oeffnen", command=self.open_rule_editor_from_rework).pack(side="left", padx=(6, 0))
        tk.Button(controls, text="Nacharbeit wiederholen", command=self.retry_selected_rework_items).pack(
            side="left", padx=(6, 0)
        )
        tk.Button(controls, text="Rules validieren", command=self.validate_rules).pack(side="left", padx=(6, 0))
        tk.Button(controls, text="Assay-Kandidaten prüfen", command=self.preview_assay_candidates).pack(
            side="left", padx=(6, 0)
        )
        tk.Label(controls, text="Filter").pack(side="left", padx=(12, 4))
        self.cmb_rework_filter = ttk.Combobox(
            controls,
            textvariable=self.var_rework_filter,
            values=list(REWORK_FILTER_LABELS),
            state="readonly",
            width=24,
        )
        self.cmb_rework_filter.pack(side="left")
        self.cmb_rework_filter.bind("<<ComboboxSelected>>", self._on_rework_filter_changed)
        self.lbl_validation = tk.Label(parent, text="Noch keine Validierung.", anchor="w")
        self.lbl_validation.pack(fill="x", padx=8, pady=(0, 8))

        rework_frame = tk.LabelFrame(parent, text="Nacharbeit aus fehlgeschlagenen Arbeitslisten-Jobs")
        rework_frame.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.tree_rework, rework_tree_frame = create_scrollable_treeview(
            rework_frame,
            columns=("file", "error_label", "queue_status", "job_id", "context_label"),
            show="headings",
            height=8,
        )
        rework_headings = {
            "file": "Datei",
            "error_label": "Fehler",
            "queue_status": "Status",
            "job_id": "Job-ID",
            "context_label": "Kontext",
        }
        for col, title, width in (
            ("file", "Datei", 190),
            ("error_label", "Fehler", 180),
            ("queue_status", "Status", 110),
            ("job_id", "Job-ID", 140),
            ("context_label", "Kontext", 180),
        ):
            self.tree_rework.column(col, width=width, anchor="w")
        self._tree_rework_sorter = TreeviewSorter(self.tree_rework)
        self._tree_rework_sorter.attach(rework_headings)
        rework_tree_frame.pack(fill="both", expand=True, padx=8, pady=8)
        self.tree_rework.bind("<<TreeviewSelect>>", self.on_rework_selected)

        candidate_frame = tk.LabelFrame(rework_frame, text="Assay-Kandidaten")
        candidate_frame.pack(fill="x", padx=8, pady=(0, 8))
        self.lbl_rework_candidates = tk.Label(
            candidate_frame,
            text="Noch keine Kandidaten geprüft.",
            anchor="w",
        )
        self.lbl_rework_candidates.pack(fill="x", padx=8, pady=(8, 4))
        self.tree_rework_candidates, candidates_frame = create_scrollable_treeview(
            candidate_frame,
            columns=("assay_key", "name", "file", "line_no", "status", "confidence", "reason"),
            show="headings",
            height=4,
        )
        for col, title, width in (
            ("assay_key", "Assay", 190),
            ("name", "Namenshinweis", 150),
            ("file", "Datei", 170),
            ("line_no", "Zeile", 55),
            ("status", "Status", 95),
            ("confidence", "Confidence", 85),
            ("reason", "Grund", 120),
        ):
            self.tree_rework_candidates.heading(col, text=title)
            self.tree_rework_candidates.column(col, width=width, anchor="w")
        candidates_frame.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        tk.Button(
            candidate_frame,
            text="Draft aus Kandidat erstellen",
            command=self.create_draft_from_rework_candidate,
        ).pack(anchor="w", padx=8, pady=(0, 8))

        self.txt_rework_detail = tk.Text(rework_frame, height=10, wrap="word")
        self.txt_rework_detail.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.txt_rework_detail.configure(state="disabled")

    def _build_logs_tab(self, parent: tk.Frame) -> None:
        self.txt_logs = tk.Text(parent, height=20, wrap="word")
        self.txt_logs.pack(fill="both", expand=True, padx=8, pady=8)
        self.txt_logs.configure(state="disabled")

    def _build_duplicates_tab(self, parent: tk.Frame) -> None:
        controls = tk.Frame(parent)
        controls.pack(fill="x", padx=8, pady=8)
        tk.Label(controls, text="Status").pack(side="left")
        ttk.Combobox(
            controls,
            textvariable=self.var_duplicate_status,
            values=("pending", "deleted"),
            state="readonly",
            width=12,
        ).pack(side="left", padx=(4, 8))
        tk.Button(controls, text="Aktualisieren", command=self.refresh_duplicates).pack(side="left")
        tk.Button(controls, text="Kandidat verwerfen", command=self.discard_selected_duplicate).pack(side="left", padx=(6, 0))

        self.tree_duplicates, duplicates_frame = create_scrollable_treeview(
            parent,
            columns=("id", "status", "assay", "device", "detected", "existing", "dedupe"),
            show="headings",
            height=7,
        )
        for col, title, width in (
            ("id", "ID", 70),
            ("status", "Status", 150),
            ("assay", "Assay", 110),
            ("device", "Geraet", 120),
            ("detected", "Erkannt am", 190),
            ("existing", "Existing Run", 100),
            ("dedupe", "Dedupe-Key", 360),
        ):
            self.tree_duplicates.heading(col, text=title)
            self.tree_duplicates.column(col, width=width, anchor="w")
        duplicates_frame.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.tree_duplicates.bind("<<TreeviewSelect>>", self.on_duplicate_selected)

        self.txt_duplicate_detail = tk.Text(parent, height=8, wrap="word")
        self.txt_duplicate_detail.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.tree_duplicate_fields, duplicate_fields_frame = create_scrollable_treeview(
            parent,
            columns=("field", "existing", "candidate", "same"),
            show="headings",
            height=6,
        )
        for col, title, width in (
            ("field", "Feld", 180),
            ("existing", "Bestehend", 300),
            ("candidate", "Kandidat", 300),
            ("same", "Gleich", 70),
        ):
            self.tree_duplicate_fields.heading(col, text=title)
            self.tree_duplicate_fields.column(col, width=width, anchor="w")
        duplicate_fields_frame.pack(fill="both", expand=True, padx=8, pady=(0, 8))

    def _build_database_tab(self, parent: tk.Frame) -> None:
        controls = tk.Frame(parent)
        controls.pack(fill="x", padx=8, pady=8)
        tk.Button(controls, text="Datenbank laden", command=self.refresh_database).pack(side="left")
        tk.Label(controls, text="Assay").pack(side="left", padx=(12, 4))
        self.cmb_db_assay = ttk.Combobox(controls, textvariable=self.var_db_assay, state="readonly", width=34)
        self.cmb_db_assay.pack(side="left")
        self.cmb_db_assay.bind("<<ComboboxSelected>>", self.on_db_assay_selected)
        tk.Label(controls, text="CHARGE").pack(side="left", padx=(12, 4))
        self.cmb_db_charge = ttk.Combobox(controls, textvariable=self.var_db_charge, state="readonly", width=18)
        self.cmb_db_charge.pack(side="left")
        tk.Button(controls, text="Einträge anzeigen", command=self.show_database_runs).pack(side="left", padx=(12, 0))
        tk.Button(controls, text="Spalten ein-/ausblenden...", command=self.configure_database_columns).pack(
            side="left", padx=(6, 0)
        )

        status = tk.Frame(parent)
        status.pack(fill="x", padx=8, pady=(0, 6))
        tk.Label(status, textvariable=self.var_db_status, anchor="w").pack(side="left", fill="x", expand=True)

        self.tree_db_runs, db_runs_frame = create_scrollable_treeview(
            parent,
            columns=tuple(self._db_visible_columns),
            show="headings",
            height=14,
            horizontal=True,
        )
        self._apply_result_columns(self._db_visible_columns, self._db_runs)
        db_runs_frame.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.tree_db_runs.bind("<<TreeviewSelect>>", self.on_database_run_selected)

        self.txt_db_detail = tk.Text(parent, height=10, wrap="word")
        self.txt_db_detail.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self._set_text(self.txt_db_detail, "")

    def _database_store_spec(self) -> dict[str, str]:
        return {"driver": "sqlite", "path": str(self._sqlite_path())}

    def _selected_db_assay_key(self) -> str:
        index = self.cmb_db_assay.current()
        return self._db_assay_choices[index]["assay_key"] if 0 <= index < len(self._db_assay_choices) else ""

    def _build_db_display_context(self, assay_key: str) -> dict[str, object]:
        column_mapping: dict[str, str] = {}
        if assay_key:
            try:
                ruleset = resolve_ruleset(
                    assay_key,
                    str(self.project_root / "rules"),
                    str(self.project_root / "rules" / "index.json"),
                )
                excel_rules = ruleset.data.get("excel_rules")
                if isinstance(excel_rules, dict):
                    raw_map = excel_rules.get("column_mapping")
                    if isinstance(raw_map, dict):
                        column_mapping = {str(k): str(v) for k, v in raw_map.items()}
            except Exception:
                column_mapping = {}
        return build_result_display_context(self._db_rulesets, [assay_key], column_mapping)

    def refresh_database(self) -> None:
        status = get_result_store_status(self._database_store_spec())
        self.var_db_status.set(str(status.get("message") or "Unbekannter Status."))
        if not status.get("available"):
            self.cmb_db_assay.configure(values=[])
            self.cmb_db_charge.configure(values=[])
            self.var_db_assay.set("")
            self.var_db_charge.set("")
            self._db_assay_choices = []
            self._db_rulesets = []
            self._db_display_context = {"assay_labels": {}, "payload_labels": {}}
            self._db_runs = []
            self._db_runs_by_id = {}
            self._apply_result_columns(self._db_visible_columns, self._db_runs)
            self._set_text(self.txt_db_detail, "")
            self._log(f"Datenbank: {status.get('message', 'nicht verfügbar')}")
            return

        try:
            self._db_rulesets = list(list_rulesets(str(self.project_root)))
        except Exception:
            self._db_rulesets = []

        controller = ResultsController(self.project_root, settings_provider=lambda: DesktopSettings("sqlite", str(self._sqlite_path())))
        assays = controller.list_assays()
        choices = [{"label": row.assay_name or "Assayname fehlt", "assay_key": row.assay_key} for row in assays]
        assay_keys = [row.assay_key for row in assays]
        previous = self._selected_db_assay_key()
        self._db_assay_choices = choices
        labels = [row["label"] for row in choices]
        self.cmb_db_assay.configure(values=labels)
        if labels:
            self.cmb_db_assay.current(next((index for index, row in enumerate(choices) if row["assay_key"] == previous), 0))
        elif not labels:
            self.var_db_assay.set("")
        self.on_db_assay_selected()
        warnings = status.get("schema_warnings") or []
        if warnings:
            self.var_db_status.set(f"{status.get('message', '')} | {'; '.join(warnings)}")
        self._log(f"Datenbank geladen: {len(assay_keys)} Assay(s).")

    def on_db_assay_selected(self, _event: object = None) -> None:
        assay_key = self._selected_db_assay_key()
        if not assay_key:
            self.cmb_db_charge.configure(values=[""])
            self.var_db_charge.set("")
            return
        charges = [""] + [row["lot_id"] for row in list_result_charges(self._database_store_spec(), assay_key)]
        self.cmb_db_charge.configure(values=charges)
        if self.var_db_charge.get() not in charges:
            self.var_db_charge.set("")

    def show_database_runs(self) -> None:
        assay_key = self._selected_db_assay_key()
        if not assay_key:
            messagebox.showinfo("Datenbank", "Bitte Assay wählen.")
            return
        charge = self.var_db_charge.get().strip() or None
        result = list_result_runs(
            self._database_store_spec(),
            assay_key=assay_key,
            charge=charge,
        )
        self._db_runs = list(result.get("runs") or [])
        controller = ResultsController(self.project_root, settings_provider=lambda: DesktopSettings("sqlite", str(self._sqlite_path())))
        names = {row.id: row.assay_name for row in controller.list_runs(assay_key=assay_key, charge=charge).runs}
        self._db_runs = [{**row, "assay_name": names.get(row.get("id"), "Assayname fehlt")} for row in self._db_runs]
        self._db_runs_by_id = {str(run.get("id")): run for run in self._db_runs if run.get("id") is not None}
        self._db_display_context = self._build_db_display_context(assay_key)
        self._db_column_catalog = build_result_column_catalog(self._db_runs, self._db_display_context)
        visible = normalize_visible_result_columns(self._db_visible_columns, self._db_column_catalog)
        self._apply_result_columns(visible, self._db_runs)
        status_parts = [f"{result.get('total_returned', 0)} Eintrag/Einträge"]
        if result.get("truncated"):
            status_parts.append("Anzeige auf 500 Einträge begrenzt")
        self.var_db_status.set(" | ".join(status_parts))
        self._set_text(self.txt_db_detail, "")
        self._log(f"Datenbank-Einträge geladen: {result.get('total_returned', 0)}.")

    def configure_database_columns(self) -> None:
        if not self._db_column_catalog:
            self._db_column_catalog = build_result_column_catalog(self._db_runs, self._db_display_context)
        if not self._db_column_catalog:
            messagebox.showinfo("Datenbank", "Bitte zuerst Einträge laden.")
            return

        dialog = tk.Toplevel(self)
        dialog.title("Spalten ein-/ausblenden")
        dialog.transient(self)
        dialog.grab_set()

        vars_by_id: dict[str, tk.BooleanVar] = {}
        frame = tk.Frame(dialog)
        frame.pack(fill="both", expand=True, padx=10, pady=10)
        for col_id in sorted(self._db_column_catalog.keys(), key=lambda key: self._db_column_catalog[key].lower()):
            var = tk.BooleanVar(value=col_id in self._db_visible_columns)
            vars_by_id[col_id] = var
            tk.Checkbutton(frame, text=self._db_column_catalog[col_id], variable=var).pack(anchor="w")

        buttons = tk.Frame(dialog)
        buttons.pack(fill="x", padx=10, pady=(0, 10))

        def apply_columns() -> None:
            selected = [col_id for col_id, var in vars_by_id.items() if var.get()]
            self._db_visible_columns = normalize_visible_result_columns(selected, self._db_column_catalog)
            self._apply_result_columns(self._db_visible_columns, self._db_runs)
            dialog.destroy()

        tk.Button(buttons, text="Übernehmen", command=apply_columns).pack(side="right")
        tk.Button(buttons, text="Abbrechen", command=dialog.destroy).pack(side="right", padx=(0, 6))

    def _apply_result_columns(self, visible_columns: list[str], runs: list[dict[str, object]]) -> None:
        self._db_column_catalog = build_result_column_catalog(runs, self._db_display_context)
        self._db_visible_columns = list(visible_columns)
        for item in self.tree_db_runs.get_children():
            self.tree_db_runs.delete(item)

        headings = {
            col_id: self._db_column_catalog.get(col_id, col_id)
            for col_id in visible_columns
        }
        self.tree_db_runs["columns"] = tuple(visible_columns)
        for col_id in visible_columns:
            title = headings.get(col_id, col_id)
            self.tree_db_runs.heading(col_id, text=title)
            width = 360 if col_id == "meta:pdf_path" else 140
            self.tree_db_runs.column(col_id, width=width, anchor="w")

        for run in runs:
            run_id = run.get("id")
            if run_id is None:
                continue
            iid = str(run_id)
            self.tree_db_runs.insert(
                "",
                tk.END,
                iid=iid,
                values=format_result_run_row(run, visible_columns, self._db_display_context),
            )

        self._tree_db_sorter = TreeviewSorter(self.tree_db_runs)
        self._tree_db_sorter.attach(headings)

    def on_database_run_selected(self, _event: object = None) -> None:
        sel = self.tree_db_runs.selection()
        if not sel:
            return
        run = self._db_runs_by_id.get(str(sel[0]))
        if not run:
            return
        self._set_text(self.txt_db_detail, format_result_run_detail(run))

    def _build_admin_tab(self, parent: tk.Frame) -> None:
        controls = tk.Frame(parent)
        controls.pack(fill="x", padx=8, pady=8)
        tk.Button(controls, text="Queue aktualisieren", command=self.refresh_queue).pack(side="left")
        self.tree_queue, queue_frame = create_scrollable_treeview(
            parent,
            columns=("job_id", "file", "status", "source", "attempts", "last_error", "updated_at", "path"),
            show="headings",
            height=12,
        )
        queue_headings = {
            "job_id": "Job-ID",
            "file": "Datei",
            "status": "Status",
            "source": "Quelle",
            "attempts": "Versuche",
            "last_error": "Letzter Fehler",
            "updated_at": "Aktualisiert",
            "path": "Pfad",
        }
        for col, title, width in (
            ("job_id", "Job-ID", 140),
            ("file", "Datei", 180),
            ("status", "Status", 100),
            ("source", "Quelle", 100),
            ("attempts", "Versuche", 70),
            ("last_error", "Letzter Fehler", 220),
            ("updated_at", "Aktualisiert", 170),
            ("path", "Pfad", 360),
        ):
            self.tree_queue.column(col, width=width, anchor="w")
        self._tree_queue_sorter = TreeviewSorter(
            self.tree_queue,
            numeric_columns=("attempts",),
            date_columns=("updated_at",),
        )
        self._tree_queue_sorter.attach(queue_headings)
        queue_frame.pack(fill="both", expand=True, padx=8, pady=(0, 8))

    def _selected_device_id(self) -> str | None:
        return self._device_choice_to_id.get(self.var_device_choice.get())

    def _sqlite_path(self) -> Path:
        value = self.var_sqlite_path.get().strip()
        return Path(value) if value else self.project_root / "output" / "final" / "results.sqlite3"

    def _refresh_devices(self) -> None:
        choices: list[str] = []
        self._device_choice_to_id = {}
        for device in list_devices(self.project_root, store_spec={"driver": "sqlite", "path": str(self._sqlite_path())}):
            row = format_device_choice(device)
            label = row["label"]
            if not label:
                continue
            choices.append(label)
            self._device_choice_to_id[label] = row["device_id"]
        self.cmb_devices.configure(values=choices)
        if choices and self.var_device_choice.get() not in choices:
            self.var_device_choice.set(choices[0])
        self._refresh_options_summary()

    def _refresh_options_summary(self) -> None:
        lines = format_runtime_options_summary(
            {
                "output_mode": self.var_output_mode.get(),
                "sqlite_path": self.var_sqlite_path.get(),
                "watch_dir": self.var_watch_dir.get(),
                "device_id": self._selected_device_id(),
            }
        )
        self._set_text(self.txt_options, "\n".join(lines))

    def _log(self, message: str) -> None:
        self.txt_logs.configure(state="normal")
        self.txt_logs.insert(tk.END, message + "\n")
        self.txt_logs.see(tk.END)
        self.txt_logs.configure(state="disabled")
        self.var_status.set(message)

    def _set_text(self, widget: tk.Text, text: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", tk.END)
        widget.insert(tk.END, text)
        widget.configure(state="disabled")

    def pick_watch_dir(self) -> None:
        selected = filedialog.askdirectory(title="Watch-Ordner waehlen")
        if selected:
            self.var_watch_dir.set(selected)
            self._refresh_options_summary()

    def start_auto_watch(self) -> None:
        if self._auto_watch_active:
            return
        self._auto_watch_active = True
        self._auto_watch_last_warning = ""
        self.var_auto_watch_status.set("Auto-Suche: aktiv")
        self._log("Auto-Suche gestartet.")
        self._schedule_auto_watch(delay_ms=0)

    def stop_auto_watch(self, *, log: bool = True) -> None:
        was_active = self._auto_watch_active
        self._auto_watch_active = False
        if self._auto_watch_after_id is not None:
            try:
                self.after_cancel(self._auto_watch_after_id)
            except tk.TclError:
                pass
            self._auto_watch_after_id = None
        self.var_auto_watch_status.set("Auto-Suche: inaktiv")
        if log and was_active:
            self._log("Auto-Suche gestoppt.")

    def _schedule_auto_watch(self, *, delay_ms: int | None = None) -> None:
        if not self._auto_watch_active:
            return
        delay = int(self._auto_watch_interval_s * 1000) if delay_ms is None else max(0, delay_ms)
        self._auto_watch_after_id = self.after(delay, self._run_auto_watch_scan)

    def _build_known_paths_for_scanner(self) -> set[str]:
        known = {row.get("path", "") for row in self._watch_rows.values() if row.get("path")}
        for job in list_jobs(str(self.project_root)):
            queue_row = format_queue_job_row(job)
            if queue_row.get("path"):
                known.add(queue_row["path"])
        known.update(self._auto_watch_suppressed_paths)
        return known

    def _run_auto_watch_scan(self) -> None:
        self._auto_watch_after_id = None
        if not self._auto_watch_active:
            return
        try:
            if self._busy:
                self.var_auto_watch_status.set("Auto-Suche: aktiv")
                return

            known_paths = self._build_known_paths_for_scanner()
            result = self._auto_watch_scanner.scan(
                self.var_watch_dir.get().strip(),
                known_paths,
                self._auto_watch_stable_window_s,
                recursive=self.var_watch_recursive.get(),
            )
            self.var_auto_watch_last_scan.set(f"Letzter Scan: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
            self.var_auto_watch_found.set(
                f"Neue PDFs: {len(result.stable_new_paths)} | Beobachtet: {result.observed_count}"
            )

            if result.warning:
                self.var_auto_watch_status.set("Auto-Suche: Warnung")
                if result.warning != self._auto_watch_last_warning:
                    self._log(f"Auto-Suche Warnung: {result.warning}")
                self._auto_watch_last_warning = result.warning
                return

            self.var_auto_watch_status.set("Auto-Suche: aktiv")
            if self._auto_watch_last_warning:
                self._log("Auto-Suche wieder OK.")
                self._auto_watch_last_warning = ""

            if result.stable_new_paths:
                queued_count = 0
                for path in result.stable_new_paths:
                    try:
                        enqueue_pdf_job(
                            str(self.project_root),
                            path,
                            source="test-app-auto-watch",
                        )
                        self._auto_watch_suppressed_paths.add(path)
                        queued_count += 1
                    except Exception as e:
                        self._log(f"Auto-Suche Fehler beim Vormerken von {Path(path).name}: {e}")
                if queued_count:
                    self.refresh_queue()
                    self._log(f"Auto-Suche: {queued_count} PDF(s) für Extraktion vorgemerkt.")
        except Exception as e:
            warning = f"auto_watch_error: {e}"
            self.var_auto_watch_status.set("Auto-Suche: Warnung")
            if warning != self._auto_watch_last_warning:
                self._log(f"Auto-Suche Warnung: {warning}")
            self._auto_watch_last_warning = warning
        finally:
            if self._auto_watch_active:
                self._schedule_auto_watch()

    def scan_watch_dir(self) -> None:
        recursive = self.var_watch_recursive.get()
        paths = list_watch_pdf_paths(self.var_watch_dir.get().strip(), recursive=recursive)
        queued_count, skipped_count, error_count = self._enqueue_paths(paths, source="test-app-watch")
        self.refresh_queue()
        recursive_label = "ja" if recursive else "nein"
        self._log(
            f"Ergebnisse gesucht: {len(paths)} PDF(s), vorgemerkt={queued_count}, "
            f"übersprungen={skipped_count}, Fehler={error_count}, rekursiv={recursive_label}"
        )

    def pick_manual_files(self) -> None:
        files = filedialog.askopenfilenames(title="PDFs waehlen", filetypes=[("PDF Dateien", "*.pdf")])
        queued_count, skipped_count, error_count = self._enqueue_paths(files, source="test-app-manual")
        self.refresh_queue()
        self._log(
            f"Dateien hinzugefügt: {len(files)} PDF(s), vorgemerkt={queued_count}, "
            f"übersprungen={skipped_count}, Fehler={error_count}"
        )

    def _enqueue_paths(self, paths: list[str] | tuple[str, ...], *, source: str) -> tuple[int, int, int]:
        queued_count = 0
        skipped_count = 0
        error_count = 0
        for path in paths:
            try:
                job = enqueue_pdf_job(str(self.project_root), str(path), source=source)
                status = str(job.get("status", "") if isinstance(job, dict) else getattr(job, "status", ""))
                if status == "PENDING":
                    queued_count += 1
                else:
                    skipped_count += 1
            except Exception as e:
                error_count += 1
                self._log(f"Vormerken fehlgeschlagen bei {Path(path).name}: {e}")
        return queued_count, skipped_count, error_count

    def _upsert_file_rows(self, rows: list[dict[str, str]], *, replace_source: str | None = None) -> None:
        if replace_source is not None:
            self._watch_rows = {
                key: row
                for key, row in self._watch_rows.items()
                if row.get("source") != replace_source
            }
        for row in rows:
            key = normalize_file_row_key(row.get("path", ""))
            if not key:
                continue
            current = dict(self._watch_rows.get(key, {}))
            current.update(row)
            self._watch_rows[key] = current
        self._render_file_rows()

    def _render_file_rows(self) -> None:
        for item in self.tree_files.get_children():
            self.tree_files.delete(item)
        for key, row in self._watch_rows.items():
            display = format_extractor_file_row(row)
            self.tree_files.insert(
                "",
                tk.END,
                iid=key,
                values=(
                    display["file"],
                    display["source"],
                    display["queue_status"],
                    display["device_id"],
                    display["last_error"],
                    display["action"],
                    display["path"],
                    display["job_id"],
                ),
            )
        self._tree_files_sorter.resort()

    def start_extraction(self) -> None:
        pending_count = sum(1 for job in list_jobs(str(self.project_root)) if job.status == "PENDING")
        if pending_count == 0:
            messagebox.showinfo("Extraktion", "Keine wartenden Ergebnisse in der Arbeitsliste.")
            return
        if not self._start_background_action("Extraktion laeuft..."):
            return
        self._extraction_running = True
        self._stop_extraction_event.clear()
        self.btn_stop_extraction.configure(state=tk.NORMAL)
        snapshot = self._build_worker_config_snapshot()
        threading.Thread(target=self._process_queue_thread, args=(snapshot, pending_count), daemon=True).start()

    def start_selected_files(self) -> None:
        self.start_extraction()

    def retry_selected_failed_jobs(self) -> None:
        selected = list(self.tree_files.selection())
        if not selected:
            messagebox.showinfo("Arbeitsliste", "Bitte fehlgeschlagene Ergebnisse auswählen.")
            return
        restarted = 0
        skipped = 0
        for key in selected:
            row = self._watch_rows.get(str(key))
            if not row:
                skipped += 1
                continue
            if row.get("queue_status") != "FAILED" or not row.get("job_id"):
                skipped += 1
                continue
            try:
                retry_failed(str(self.project_root), row["job_id"])
                restarted += 1
            except Exception as e:
                skipped += 1
                self._log(f"Erneut starten fehlgeschlagen: {row.get('file', row.get('job_id', '?'))} | {e}")
        self.refresh_queue()
        self._log(f"Erneut gestartet: {restarted} Ergebnis(se). Übersprungen: {skipped}.")

    def stop_extraction(self) -> None:
        if not self._extraction_running:
            return
        self._stop_extraction_event.set()
        self.var_status.set("Extraktion wird nach aktuellem Ergebnis gestoppt...")
        self.btn_stop_extraction.configure(state=tk.DISABLED)

    def _build_worker_config_snapshot(self) -> QueueWorkerConfig:
        return QueueWorkerConfig(
            output_mode=self.var_output_mode.get(),
            sqlite_path=self.var_sqlite_path.get().strip() or None,
            device_id=self._selected_device_id(),
            queue_processing_ttl_s=self._queue_processing_ttl_s,
            queue_claim_lock_ttl_s=self._queue_claim_lock_ttl_s,
            queue_max_attempts=self._queue_max_attempts,
            pipeline_lock_ttl_s=self._pipeline_lock_ttl_s,
            sqlite_busy_timeout_ms=self._sqlite_busy_timeout_ms,
            sqlite_retry_count=self._sqlite_retry_count,
            sqlite_retry_sleep_s=self._sqlite_retry_sleep_s,
        )

    def _start_background_action(self, message: str) -> bool:
        if self._busy:
            self._log("Aktion laeuft bereits.")
            return False
        self._busy = True
        self.var_technical_status.set("running")
        self.var_status.set(message)
        self.progress.configure(mode="indeterminate")
        self.progress.start(10)
        self._set_action_buttons_state(tk.DISABLED)
        return True

    def _set_action_buttons_state(self, state: str) -> None:
        for button in self._action_buttons:
            button.configure(state=state)

    def _process_queue_thread(self, snapshot: QueueWorkerConfig, pending_count: int) -> None:
        processed_count = 0
        stopped = False
        final_error = ""
        try:
            for _ in range(pending_count):
                if self._stop_extraction_event.is_set():
                    stopped = True
                    break
                result = process_next_pending(self.project_root, snapshot)
                if not result.processed:
                    break
                processed_count += 1
                self.after(
                    0,
                    lambda r=result, count=processed_count: self._handle_extraction_progress(
                        r,
                        count,
                        pending_count,
                    ),
                )
                if result.queue_status == "PENDING":
                    break
                if self._stop_extraction_event.is_set():
                    stopped = True
                    break
        except Exception as e:
            final_error = f"Extraktion abgebrochen: {e}"
        self.after(
            0,
            lambda: self._finish_queue_processing(
                processed_count,
                pending_count,
                stopped or self._stop_extraction_event.is_set(),
                final_error,
            ),
        )

    def _handle_extraction_progress(self, result, processed_count: int, pending_count: int) -> None:
        name = Path(result.pdf_path).name if result.pdf_path else result.job_id
        status = result.queue_status or result.submit_status or "unbekannt"
        self._log(f"Extraktion: {processed_count}/{pending_count} {name} -> {status}")
        self.refresh_queue()

    def _finish_queue_processing(
        self,
        processed_count: int,
        pending_count: int,
        stopped: bool,
        final_error: str = "",
    ) -> None:
        try:
            if final_error:
                self._log(final_error)
            elif processed_count == 0:
                self._log("Keine wartenden Ergebnisse in der Arbeitsliste.")
            elif stopped:
                self._log(f"Extraktion nach aktuellem Ergebnis gestoppt: {processed_count}/{pending_count} Job(s).")
            else:
                self._log(f"Extraktion abgeschlossen: {processed_count} Job(s) verarbeitet.")
            self.refresh_queue()
        finally:
            self._busy = False
            self._extraction_running = False
            self._stop_extraction_event.clear()
            self.progress.stop()
            self.progress.configure(mode="determinate", value=0)
            self.var_technical_status.set("idle")
            self.btn_stop_extraction.configure(state=tk.DISABLED)
            self._set_action_buttons_state(tk.NORMAL)

    def refresh_queue(self) -> None:
        jobs = list_jobs(str(self.project_root))
        rows = [format_queue_job_row(job) for job in jobs]
        if self._admin_enabled:
            for item in self.tree_queue.get_children():
                self.tree_queue.delete(item)
            for row in rows:
                iid = row["job_id"] or row["path"]
                self.tree_queue.insert(
                    "",
                    tk.END,
                    iid=iid,
                    values=(
                        row["job_id"],
                        row["file"],
                        row["status"],
                        row["source"],
                        row["attempts"],
                        row["last_error"],
                        row["updated_at"],
                        row["path"],
                    ),
                )
            self._tree_queue_sorter.resort()
        merged_rows = merge_file_rows_with_queue(
            [],
            jobs,
            include_queue_only=True,
        )
        self._watch_rows = {
            normalize_file_row_key(row.get("path", "")): row
            for row in merged_rows
            if normalize_file_row_key(row.get("path", ""))
        }
        self._render_file_rows()

    def validate_rules(self) -> None:
        report = validate_rules_integrity(
            str(self.project_root / "rules"),
            str(self.project_root / "rules" / "index.json"),
        )
        status = format_validation_status(report)
        self.lbl_validation.configure(text=f"{status['status']} | {status['summary']}")
        self._log(f"Rules validiert: {status['summary']}")

    def open_rule_editor(self) -> None:
        if getattr(sys, "frozen", False):
            env = os.environ.copy()
            env["ARE_HOME"] = str(self.project_root)
            env["ARE_START_RULE_EDITOR"] = "1"
            subprocess.Popen([sys.executable], cwd=str(self.project_root), env=env)
            self._log("Rule Editor gestartet.")
            return

        script = self.project_root / "rule_editor_main.py"
        if not script.exists():
            messagebox.showerror("Rule Editor", f"Nicht gefunden:\n{script}")
            return
        subprocess.Popen([sys.executable, str(script)], cwd=str(self.project_root))
        self._log("Rule Editor gestartet.")

    def refresh_rework_items(self) -> None:
        self._set_text(self.txt_rework_detail, "")
        self._clear_rework_candidates("Noch keine Kandidaten geprüft.")
        jobs = list_jobs(str(self.project_root))
        self._rework_items_all = build_rework_items(str(self.project_root), jobs)
        filtered = filter_rework_items(self._rework_items_all, self.var_rework_filter.get())
        self._render_rework_table(filtered)
        self._log(
            f"Nacharbeit aktualisiert: {len(self._rework_items_all)} geladen, "
            f"{len(filtered)} angezeigt."
        )

    def _on_rework_filter_changed(self, _event: object = None) -> None:
        filtered = filter_rework_items(self._rework_items_all, self.var_rework_filter.get())
        self._set_text(self.txt_rework_detail, "")
        self._clear_rework_candidates("Noch keine Kandidaten geprüft.")
        self._render_rework_table(filtered)

    def _render_rework_table(self, items: list[dict[str, object]]) -> None:
        for item in self.tree_rework.get_children():
            self.tree_rework.delete(item)
        self._rework_items = {str(item["item_id"]): item for item in items}
        for item in items:
            summary = format_rework_item_summary(item)
            item_id = str(item["item_id"])
            self.tree_rework.insert(
                "",
                tk.END,
                iid=item_id,
                values=(
                    summary["file"],
                    summary["error_label"],
                    summary["queue_status"],
                    summary["job_id"],
                    summary["context_label"],
                ),
            )
        self._tree_rework_sorter.resort()

    def on_rework_selected(self, _event: object = None) -> None:
        selection = self.tree_rework.selection()
        if not selection:
            return
        self._clear_rework_candidates("Noch keine Kandidaten geprüft.")
        item = self._rework_items.get(str(selection[0]))
        if item:
            self._set_text(self.txt_rework_detail, format_rework_item_detail(item))

    def _clear_rework_candidates(self, message: str) -> None:
        for row_id in self.tree_rework_candidates.get_children():
            self.tree_rework_candidates.delete(row_id)
        self._rework_candidates_by_id = {}
        self.lbl_rework_candidates.configure(text=message)

    def _render_rework_candidates(self, candidates: list[dict[str, str]], message: str) -> None:
        self._clear_rework_candidates(message)
        for candidate in candidates:
            candidate_id = str(candidate.get("candidate_id", "") or "").strip()
            if not candidate_id:
                continue
            self._rework_candidates_by_id[candidate_id] = dict(candidate)
            status = REWORK_CANDIDATE_STATUS_LABELS.get(
                str(candidate.get("known_status", "")),
                str(candidate.get("known_status", "")),
            )
            self.tree_rework_candidates.insert(
                "",
                tk.END,
                iid=candidate_id,
                values=(
                    candidate.get("assay_name") or "Assayname fehlt",
                    candidate.get("assay_name_hint") or "-",
                    candidate.get("test_file") or "-",
                    candidate.get("line_no") or "-",
                    status,
                    candidate.get("confidence") or "-",
                    candidate.get("reason") or "-",
                ),
            )

    def preview_assay_candidates(self) -> None:
        selection = self.tree_rework.selection()
        if not selection:
            messagebox.showinfo("Nacharbeit", "Bitte zuerst einen Eintrag auswaehlen.")
            return
        item = self._rework_items.get(str(selection[0]))
        if not item:
            return
        if str(item.get("error_label", "")) != "Assay nicht erkannt":
            messagebox.showinfo(
                "Nacharbeit",
                "Assay-Kandidatenpruefung ist nur fuer 'Assay nicht erkannt' verfuegbar.",
            )
            return

        normalized_dump = str(item.get("normalized_dump", "") or "").strip()
        if not normalized_dump or not Path(normalized_dump).exists():
            self._clear_rework_candidates("Kein normalisierter Kontext vorhanden.")
            return

        try:
            text = Path(normalized_dump).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            self._clear_rework_candidates(f"Normalisierter Kontext konnte nicht gelesen werden: {exc}")
            return

        candidates = find_assay_candidates(text)
        index_path = self.project_root / "rules" / "index.json"
        known_keys = load_known_assay_keys(str(index_path))
        if known_keys is None:
            self._log(
                "Assay-Kandidaten: rules/index.json konnte nicht gelesen werden; Status ungeprueft."
            )
        annotated = annotate_assay_candidates(candidates, known_keys)
        try:
            names = {row["assay_key"]: row.get("assay_name", "") for row in list_rulesets(str(self.project_root))}
        except (OSError, RuntimeError, ValueError):
            names = {}
        annotated = [{**row, "assay_name": names.get(row.get("assay_key"), "")} for row in annotated]
        if not annotated:
            self._clear_rework_candidates("Keine Kandidaten erkannt.")
            return

        self._render_rework_candidates(
            annotated,
            f"{len(annotated)} Kandidat(en) aus normalisiertem Kontext.",
        )
        self._log(f"Assay-Kandidaten geprueft: {len(annotated)} Kandidat(en).")

    def create_draft_from_rework_candidate(self) -> None:
        selection = self.tree_rework_candidates.selection()
        if not selection:
            messagebox.showinfo("Nacharbeit", "Bitte zuerst einen Assay-Kandidaten auswaehlen.")
            return
        candidate = self._rework_candidates_by_id.get(str(selection[0]))
        if not candidate:
            return

        known_status = str(candidate.get("known_status", ""))
        if known_status == "known":
            messagebox.showinfo(
                "Nacharbeit",
                "Regelwerk existiert bereits. Bitte Retry oder vorhandene Rule pruefen.",
            )
            return

        assay_key = str(candidate.get("assay_key", "") or "").strip()
        assay_name = str(candidate.get("assay_name_hint", "") or "").strip()
        if not assay_key or not assay_name:
            messagebox.showinfo(
                "Nacharbeit",
                "Draft erfordert Assay-Key und Namenshinweis aus einer Testzeile.",
            )
            return

        if known_status == "unchecked":
            proceed = messagebox.askokcancel(
                "Nacharbeit",
                "Index konnte nicht geprueft werden. Draft wird nur angelegt, nicht aktiviert.",
            )
            if not proceed:
                return

        try:
            result = create_draft_from_template_if_missing(
                str(self.project_root),
                assay_key,
                assay_name,
            )
        except Exception as exc:
            messagebox.showerror("Nacharbeit", f"Draft konnte nicht erstellt werden: {exc}")
            return

        draft_path = str(result["draft_path"])
        status = str(result["status"])
        if status == "created":
            self._log(f"Draft erstellt: {draft_path}")
        else:
            self._log(f"Draft existiert bereits: {draft_path}")

        rework_selection = self.tree_rework.selection()
        detail = ""
        if rework_selection:
            item = self._rework_items.get(str(rework_selection[0]))
            if item:
                detail = format_rework_item_detail(item) + "\n\n"
        detail += (
            f"Draft-Pfad: {draft_path}\n"
            f"Draft-Status: {status}\n"
            f"Assay-Key: {assay_key}\n"
            f"Assay-Name: {assay_name}"
        )
        self._set_text(self.txt_rework_detail, detail)

        if messagebox.askyesno("Nacharbeit", "Rule Editor oeffnen?"):
            self.open_rule_editor()

    def show_rework_context(self) -> None:
        selection = self.tree_rework.selection()
        if not selection:
            messagebox.showinfo("Nacharbeit", "Bitte zuerst einen Eintrag auswaehlen.")
            return
        item = self._rework_items.get(str(selection[0]))
        if not item:
            return
        detail = format_rework_item_detail(item)
        label, path = resolve_rework_context_source(item)
        content: str | None = None
        if path and Path(path).exists():
            try:
                content = Path(path).read_text(encoding="utf-8", errors="replace")
            except OSError:
                content = None
        context_text = format_rework_context_text(item, content, label, path)
        self._set_text(self.txt_rework_detail, detail + "\n\n" + context_text)

    def open_rule_editor_from_rework(self) -> None:
        selection = self.tree_rework.selection()
        if selection:
            item = self._rework_items.get(str(selection[0]))
            if item:
                pdf_path = str(item.get("pdf_path", "") or item.get("file", "?"))
                dump_path = preferred_rework_dump_path(item) or "-"
                self._log(f"Rule Editor fuer Nacharbeit: PDF={pdf_path}, Dump={dump_path}")
        self.open_rule_editor()

    def retry_selected_rework_items(self) -> None:
        selection = list(self.tree_rework.selection())
        if not selection:
            messagebox.showinfo("Nacharbeit", "Bitte fehlgeschlagene Eintraege auswaehlen.")
            return
        restarted = 0
        skipped = 0
        for item_id in selection:
            item = self._rework_items.get(str(item_id))
            if not item:
                skipped += 1
                continue
            try:
                retry_failed(str(self.project_root), str(item["job_id"]))
                restarted += 1
            except Exception as e:
                skipped += 1
                self._log(f"Erneut starten fehlgeschlagen: {item.get('file', item.get('job_id', '?'))} | {e}")
        self.refresh_queue()
        self.refresh_rework_items()
        self._log(f"Nacharbeit erneut gestartet: {restarted}. Uebersprungen: {skipped}.")

    def refresh_duplicates(self) -> None:
        for item in self.tree_duplicates.get_children():
            self.tree_duplicates.delete(item)
        for item in self.tree_duplicate_fields.get_children():
            self.tree_duplicate_fields.delete(item)
        self._set_text(self.txt_duplicate_detail, "")
        sqlite_path = self._sqlite_path()
        if not sqlite_path.exists():
            self._log(f"SQLite nicht gefunden: {sqlite_path}")
            return
        from dataclasses import asdict
        controller = ResultsController(self.project_root, settings_provider=lambda: DesktopSettings("sqlite", str(sqlite_path)))
        rows = [asdict(row) for row in controller.list_duplicate_candidates(status=self.var_duplicate_status.get())]
        for row in rows:
            summary = format_duplicate_candidate_summary(row)
            candidate_id = summary["candidate_id"]
            self.tree_duplicates.insert(
                "",
                tk.END,
                iid=candidate_id,
                values=(
                    summary["candidate_id"],
                    summary["status"],
                    summary["assay_name"],
                    summary["device_id"],
                    summary["detected_at"],
                    summary["existing_run_id"],
                    summary["dedupe_key"],
                ),
            )
        self._log(f"Duplikate geladen: {len(rows)}")

    def on_duplicate_selected(self, _event: object = None) -> None:
        from dataclasses import asdict
        from interfaces.tk.view_models import format_duplicate_detail_lines

        sel = self.tree_duplicates.selection()
        if not sel:
            return
        candidate_id = int(str(sel[0]))
        sqlite_path = self._sqlite_path()
        controller = ResultsController(self.project_root, settings_provider=lambda: DesktopSettings("sqlite", str(sqlite_path)))
        detail = controller.get_duplicate_candidate_detail(candidate_id)
        if not detail:
            return
        self._duplicate_details[candidate_id] = asdict(detail)
        self._set_text(self.txt_duplicate_detail, format_duplicate_detail_lines(detail))
        for item in self.tree_duplicate_fields.get_children():
            self.tree_duplicate_fields.delete(item)
        for idx, row in enumerate(detail.field_comparison):
            self.tree_duplicate_fields.insert(
                "",
                tk.END,
                iid=f"{candidate_id}:{idx}",
                values=(row.field_key, row.existing_value, row.candidate_value, "Nein" if row.changed else "Ja"),
            )

    def discard_selected_duplicate(self) -> None:
        sel = self.tree_duplicates.selection()
        if not sel:
            messagebox.showinfo("Duplikate", "Bitte zuerst einen Kandidaten auswaehlen.")
            return
        candidate_id = int(str(sel[0]))
        detail = self._duplicate_details.get(candidate_id)
        candidate = detail.get("candidate") if isinstance(detail, dict) else None
        if isinstance(candidate, dict) and candidate.get("status") != "pending":
            messagebox.showinfo("Duplikate", "Nur pending Kandidaten koennen verworfen werden.")
            return
        discard_duplicate_candidate(str(self._sqlite_path()), candidate_id, decided_by="test-app")
        self._log(f"Duplicate-Kandidat verworfen: {candidate_id}")
        self.refresh_duplicates()

    def close_app(self) -> None:
        self.stop_auto_watch(log=False)
        self.destroy()

    def destroy(self) -> None:
        if getattr(self, "_auto_watch_active", False) or getattr(self, "_auto_watch_after_id", None):
            self.stop_auto_watch(log=False)
        super().destroy()


def main(project_root: str | Path | None = None) -> None:
    resolved_root = Path(project_root).resolve() if project_root is not None else resolve_app_root()
    if legacy_ui_enabled():
        app = LegacyTestApp(project_root=resolved_root)
    else:
        app = AnalyzerDesktopApp(project_root=resolved_root)
    app.mainloop()


def run_startup_smoke_check(project_root: str | Path | None = None) -> None:
    root = Path(project_root) if project_root is not None else resolve_app_root()
    rules_dir = root / "rules"
    index_path = rules_dir / "index.json"
    report = validate_rules_integrity(str(rules_dir), str(index_path))
    if any(bool(v) for v in report.values()):
        raise RuntimeError(f"rules_integrity_failed: {json.dumps(report, ensure_ascii=False)}")
    _ = load_runtime_config(root)


def _webview_requested() -> bool:
    if legacy_ui_enabled():
        return False
    requested = os.getenv("ARE_WEBVIEW", "").strip()
    if getattr(sys, "frozen", False):
        return requested != "0" and (Path(sys.executable).parent / "_internal" / "AREWebView").is_dir()
    return requested == "1"


def run_entry(module_file: str | Path) -> None:
    app_root = resolve_app_root(Path(module_file))
    if os.getenv("ARE_SMOKE_EXIT", "").strip() == "1":
        if getattr(sys, "frozen", False) and _webview_requested():
            from interfaces.webview.desktop import _check_packaged_client, host_command
            _check_packaged_client(host_command()[1])
        run_startup_smoke_check(app_root)
    elif os.getenv("ARE_START_RULE_EDITOR", "").strip() == "1":
        from rule_editor_main import RuleEditorWindow

        RuleEditorWindow(project_root=app_root).mainloop()
    elif _webview_requested():
        from interfaces.webview.desktop import run

        try:
            run(app_root)
        except (OSError, RuntimeError) as exc:
            if not getattr(sys, "frozen", False):
                raise
            from tkinter import messagebox
            if messagebox.askyesno("WebView nicht verfügbar", f"{exc}\n\nKlassische Ansicht öffnen?"):
                main(project_root=app_root)
    else:
        main(project_root=app_root)

LegacyTestApp = TestApp


class AnalyzerDesktopApp(tk.Tk):
    """V2.1 desktop shell (Phase 3B). Default product UI via main(); LegacyTestApp via ARE_LEGACY_UI."""

    __test__ = False

    VIEW_KEYS = (
        "dashboard",
        "results",
        "changes",
        "statistics",
        "validation",
        "rules",
        "settings",
        "diagnostics",
    )
    TASK_REFRESH = "refresh"
    TASK_PROCESSING = "processing_queue"
    TASK_BOOTSTRAP = "bootstrap"
    TASK_SETTINGS_SAVE = "settings-save"
    TASK_PDF_PREVIEW = "validation-pdf-preview"

    def __init__(
        self,
        project_root: str | Path,
        *,
        services: object | None = None,
    ) -> None:
        from interfaces.tk.desktop_theme import (
            APP_TITLE,
            DEFAULT_HEIGHT,
            DEFAULT_WIDTH,
            MIN_HEIGHT,
            MIN_WIDTH,
            NAV_WIDTH,
            configure_desktop_theme,
        )
        from interfaces.tk.task_runner import TkTaskRunner
        from interfaces.tk.view_models import DASHBOARD_REPORT_JOIN_LIMIT, NAV_LABELS, PRIMARY_NAV_KEYS, SECONDARY_NAV_KEYS
        from interfaces.tk.views import (
            DashboardView,
            ChangesView,
            DiagnosticsView,
            ResultsView,
            StatisticsView,
            RulesView,
            SettingsView,
            ValidationView,
        )
        from interfaces.tk.widgets.common import StatusBadge
        from interfaces.tk.widgets.dialogs import (
            show_confirm_dialog,
            show_details_dialog,
            show_error_dialog,
            show_info_dialog,
        )
        from src.application.api import (
            ApplicationWatchError,
            DesktopAppServices,
            PathOpenError,
            ProcessingOutcome,
            ReportNotFoundError,
            SettingsSaveError,
            SettingsValidationError,
            WatchCycleSummary,
            create_desktop_services,
        )

        super().__init__()
        self.project_root = Path(project_root).resolve()
        self._show_confirm_dialog = show_confirm_dialog
        self._show_details_dialog = show_details_dialog
        self._show_error_dialog = show_error_dialog
        self._show_info_dialog = show_info_dialog
        self._ApplicationWatchError = ApplicationWatchError
        self._PathOpenError = PathOpenError
        self._ReportNotFoundError = ReportNotFoundError
        self._SettingsSaveError = SettingsSaveError
        self._SettingsValidationError = SettingsValidationError
        self._WatchCycleSummary = WatchCycleSummary
        self._ProcessingOutcome = ProcessingOutcome
        self._dashboard_report_join_limit = DASHBOARD_REPORT_JOIN_LIMIT

        self.title(APP_TITLE)
        self.minsize(MIN_WIDTH, MIN_HEIGHT)
        self.geometry(f"{DEFAULT_WIDTH}x{DEFAULT_HEIGHT}")
        configure_desktop_theme(self)

        self._services: DesktopAppServices | None = None
        self._settings = None
        self._qc_configuration_generation = 0
        self._qc_source_generation = 0
        self._qc_source_latest = None
        self._device_label_map: dict[str, str] = {}
        self._device_inventory = None
        self._bootstrapped = False
        self._create_desktop_services = create_desktop_services
        self._task_runner = TkTaskRunner(self)
        self._watch_after_id: str | None = None
        self._watch_schedule_generation = 0
        self._last_watch_summary: WatchCycleSummary | None = None
        self._last_watch_error: str = ""
        self._refresh_generation = 0
        self._settings_save_latest_id = 0
        self._settings_save_latest = None
        self._settings_save_latest_edit_generation = 0
        self._settings_save_inflight_id: int | None = None
        self._current_view = "dashboard"
        self._validation_window_restore: tuple[str, str] | None = None
        self._validation_pdf_pending: tuple[int, str, int, int, float] | None = None
        self._navigation_generation = 0
        self._validation_navigation_generation = 0
        self._validation_direct_target = None
        self._validation_direct_request = None
        self._report_detail_generation = 0
        self._report_detail_request = None
        self._store_generation = 0
        self._validation_write_epoch = 0
        self._validation_write_key = None
        self._validation_refresh_pending = None
        self._identity_write_epoch = 0
        self._view_store_paths: dict[str, str] = {}
        self._validation_pdf_binding = None
        self._nav_buttons: dict[str, ttk.Button] = {}
        self._validation_badge: StatusBadge | None = None
        self._changes_badge: StatusBadge | None = None
        self._views: dict[str, ttk.Frame] = {}

        shell = ttk.Frame(self, style="Content.TFrame")
        shell.pack(fill="both", expand=True)
        shell.columnconfigure(1, weight=1)
        shell.rowconfigure(1, weight=1)

        nav = ttk.Frame(shell, style="Nav.TFrame", padding=(12, 18), width=NAV_WIDTH)
        self._shell_nav = nav
        nav.grid(row=0, column=0, rowspan=2, sticky="ns")
        nav.pack_propagate(False)
        brand = ttk.Frame(nav, style="Nav.TFrame", padding=(7, 4, 0, 22))
        brand.pack(fill="x")
        from interfaces.tk.desktop_theme import COLOR_CARD, COLOR_PRIMARY, FONT_FAMILY

        tk.Label(brand, text="∿", font=(FONT_FAMILY, 20), background=COLOR_PRIMARY, foreground=COLOR_CARD, padx=8, pady=1).pack(side="left", padx=(0, 9))
        brand_copy = ttk.Frame(brand, style="Nav.TFrame")
        brand_copy.pack(side="left")
        ttk.Label(brand_copy, text="Analyzer", style="NavBrand.TLabel").pack(anchor="w")
        ttk.Label(brand_copy, text="Result Extractor", style="NavBrandDetail.TLabel").pack(anchor="w", pady=(2, 0))
        ttk.Label(nav, text="A R B E I T S P L A T Z", style="NavGroup.TLabel").pack(anchor="w", padx=9, pady=(8, 7))
        for key in PRIMARY_NAV_KEYS:
            label = NAV_LABELS[key]
            if key in {"validation", "changes"}:
                row = ttk.Frame(nav, style="Nav.TFrame")
                row.pack(fill="x", pady=(0, 4))
                btn = ttk.Button(row, text=label, style="Nav.TButton", command=lambda k=key: self.show_view(k))
                btn.pack(side="left", fill="x", expand=True)
                badge = StatusBadge(row, "–")
                badge.pack(side="right", padx=(6, 2))
                if key == "validation":
                    self._validation_badge = badge
                else:
                    self._changes_badge = badge
            else:
                btn = ttk.Button(nav, text=label, style="Nav.TButton", command=lambda k=key: self.show_view(k))
                btn.pack(fill="x", pady=(0, 4))
            self._nav_buttons[key] = btn
        ttk.Label(nav, text="W E I T E R E", style="NavGroup.TLabel").pack(anchor="w", padx=9, pady=(20, 7))
        for key in SECONDARY_NAV_KEYS:
            label = NAV_LABELS[key]
            btn = ttk.Button(nav, text=label, style="Nav.TButton", command=lambda k=key: self.show_view(k))
            btn.pack(fill="x", pady=(0, 4))
            self._nav_buttons[key] = btn

        self._build_header(shell)
        content = ttk.Frame(shell, style="Content.TFrame", padding=(24, 22, 24, 18))
        self._shell_content = content
        content.grid(row=1, column=1, sticky="nsew")
        content.rowconfigure(0, weight=1)
        content.columnconfigure(0, weight=1)

        self._views["dashboard"] = DashboardView(
            content,
            on_pick_and_process_pdfs=self._pick_and_process_pdfs,
            on_open_settings=lambda: self.show_view("settings"),
            on_refresh=self.refresh_current_view,
            on_open_report=self._open_report_from_dashboard,
            on_open_selected_report=self._open_selected_dashboard_report,
            on_open_results=lambda: self.show_view("results"),
            on_open_validation=lambda: self.show_view("validation"),
        )
        self._views["results"] = ResultsView(
            content,
            on_refresh=self.refresh_current_view,
            on_open_selected=self._open_selected_report,
            on_open_pdf=self._open_report_pdf,
            on_open_output_folder=self._open_output_folder,
            on_back=self._show_results_list,
            on_occurrence_selected=lambda _occ_id: None,
            on_open_validation=self._open_selected_validation,
            on_monthly_archive=self._open_monthly_archive,
            on_find_pdf=self._find_report_pdf,
        )
        self._views["statistics"] = StatisticsView(
            content,
            on_refresh=self._open_qc_lots,
            on_qc_selected=self._load_qc_lot,
            on_configure_qc=self._configure_qc_lot,
            on_reopen_qc=self._reopen_qc_lot,
            on_close_qc=self._close_qc_lot,
            on_qc_report_selected=self._load_qc_report_version,
            on_export_qc=self._export_qc_report,
        )
        self._views["changes"] = ChangesView(content, on_refresh=self.refresh_current_view,
            on_confirm=self._confirm_identity_case, on_open_editor=self._open_identity_editor,
            on_open_pdf=self._open_identity_pdf, on_retry=self._retry_identity_case, on_find_pdf=self._find_identity_pdf)
        self._views["validation"] = ValidationView(
            content,
            on_refresh=self.refresh_current_view,
            on_save=self._save_pending_validation,
            on_open_pdf=self._open_validation_pdf,
            on_preview=self._request_validation_pdf,
            on_reanalyze=self._reanalyze_validation_cases,
            on_choose=self._choose_validation_result,
            on_edit_rules=self.open_rule_editor,
            on_case_selected=self._validation_queue_selected,
        )
        self._views["rules"] = RulesView(
            content,
            on_open_rule_editor=self.open_rule_editor,
            on_refresh=self.refresh_current_view,
            on_validate=self._validate_rules,
            on_focus=self._set_rule_editor_focus,
            on_return_identity=lambda: self.show_view("changes"),
        )
        self._views["settings"] = SettingsView(
            content,
            on_save=self._save_settings,
            on_pick_watch_input=self._pick_watch_input_folder,
            on_pick_watch_backup=self._pick_watch_backup_folder,
            on_pick_sqlite=self._pick_sqlite_path,
            on_reload_devices=self._reload_devices,
            on_open_output_folder=self._open_output_folder,
            on_manage_devices=lambda: self._open_qc_configuration("devices"),
            on_migrate_devices=lambda: self._open_qc_configuration("migrate"),
            on_manage_profiles=lambda: self._open_qc_configuration("profiles"),
        )
        self._views["diagnostics"] = DiagnosticsView(
            content,
            on_refresh=self.refresh_current_view,
            on_show_diagnosis=self._show_diagnosis_details,
            on_retry_job=self._retry_selected_job,
            on_create_draft=self._create_draft_from_candidate,
            on_show_duplicate=self._show_duplicate_details,
            on_discard_duplicate=self._discard_selected_duplicate,
        )
        self._views["dashboard"].set_actions_enabled(False)
        self._views["dashboard"].set_activity_message("Lade Anwendung …")

        self.protocol("WM_DELETE_WINDOW", self.close_app)
        self.show_view("dashboard", refresh=False)
        if services is not None:
            self._services = services
            self._finish_bootstrap()
        else:
            self._start_bootstrap()

    @property
    def services(self) -> object:
        return self._services

    @property
    def task_runner(self) -> object:
        return self._task_runner

    def _start_bootstrap(self) -> None:
        def work() -> DesktopAppServices:
            return self._create_desktop_services(self.project_root)

        def on_success(services: DesktopAppServices) -> None:
            self._services = services
            self._finish_bootstrap()

        def on_error(exc: BaseException) -> None:
            message, details = self._friendly_error_parts(exc)
            self._views["dashboard"].set_activity_message(f"Start fehlgeschlagen: {message}")
            self._show_error_dialog(self, "Start", message, details=details)

        self._task_runner.submit(self.TASK_BOOTSTRAP, work, on_success=on_success, on_error=on_error)

    def _finish_bootstrap(self) -> None:
        self._bootstrapped = True
        self._views["dashboard"].set_actions_enabled(True)
        self._views["dashboard"].set_activity_message("Bereit.")
        self._schedule_watch()
        self.refresh_current_view()

    def _set_rule_editor_focus(self, active: bool) -> None:
        """Only the direct rule workplace borrows the shell's full client area."""
        if active and self._current_view != "rules":
            return
        if active:
            self._shell_nav.grid_remove()
            self._shell_header.grid_remove()
            self._shell_content.configure(padding=0)
            self._shell_content.grid_configure(row=0, column=0, rowspan=2, columnspan=2)
        else:
            self._shell_nav.grid()
            self._shell_header.grid()
            self._shell_content.configure(padding=(24, 22, 24, 18))
            self._shell_content.grid_configure(row=1, column=1, rowspan=1, columnspan=1)

    def _require_services(self) -> bool:
        return self._bootstrapped and self._services is not None

    def show_view(self, key: str, *, refresh: bool = True) -> None:
        if key not in self.VIEW_KEYS:
            return
        previous = self._current_view
        if previous == "rules" and key != previous:
            if not self._views["rules"].prepare_leave():
                return
            self._views["rules"].invalidate_context()
        if key != previous:
            self._navigation_generation = self.__dict__.get("_navigation_generation", 0) + 1
        if previous == "results" and key != "results":
            self._report_detail_request = None
            self._report_detail_generation = self.__dict__.get("_report_detail_generation", 0) + 1
        if previous == "validation" and key != "validation":
            self._views["validation"].suspend_pdf_preview()
            self._validation_pdf_pending = None
            self._validation_pdf_binding = None
            self._validation_direct_target = None
            self._validation_direct_request = None
            self._restore_validation_window()
        self._current_view = key
        for view_key, frame in self._views.items():
            if view_key == key:
                frame.grid(row=0, column=0, sticky="nsew")
            else:
                frame.grid_remove()
        for view_key, button in self._nav_buttons.items():
            style = "NavActive.TButton" if view_key == key else "Nav.TButton"
            button.configure(style=style)
        from interfaces.tk.view_models import NAV_LABELS, SECONDARY_NAV_KEYS

        if self.__dict__.get("_header_group") is not None:
            self._header_group.configure(text="Weitere  /" if key in SECONDARY_NAV_KEYS else "Arbeitsplatz  /")
            self._header_section.configure(text=NAV_LABELS[key])
        if key == "validation" and previous != "validation":
            self._views["validation"].set_focus_mode(False)
            self._maximize_validation_window()
            self._views["validation"].resume_pdf_preview()
        if refresh:
            self.refresh_current_view()

    def _maximize_validation_window(self) -> None:
        """Keep normal title bars and remember the window state before validation."""
        if self.__dict__.get("_validation_window_restore") is not None:
            return
        try:
            previous_state, previous_geometry = self.state(), self.geometry()
            self._validation_window_restore = (previous_state, previous_geometry)
            try:
                self.state("zoomed")
            except tk.TclError:
                # Some X11 Tk builds expose maximize as an attribute instead.
                self.attributes("-zoomed", True)
        except tk.TclError:
            pass

    def _restore_validation_window(self) -> None:
        previous = self.__dict__.get("_validation_window_restore")
        self._validation_window_restore = None
        if previous is None:
            return
        state, geometry = previous
        try:
            try:
                self.state("normal")
                self.attributes("-zoomed", False)
            except tk.TclError:
                pass
            if state == "normal" and geometry:
                self.geometry(geometry)
            self.state(state if state in {"normal", "zoomed", "iconic"} else "normal")
        except tk.TclError:
            pass

    def _request_validation_pdf(self, request: tuple[int, str, int, int, float]) -> None:
        self._validation_pdf_pending = request
        view = self._views["validation"]
        item = view.selected_item()
        self._validation_pdf_binding = (request, getattr(view, "selection_context", lambda: None)(), item.store_path if item is not None else "")
        self._submit_validation_pdf_preview()

    def _submit_validation_pdf_preview(self) -> None:
        if not self._require_services() or self._current_view != "validation" or self._task_runner.shutdown:
            return
        request = self.__dict__.get("_validation_pdf_pending")
        if request is None or self._task_runner.is_active(self.TASK_PDF_PREVIEW):
            return
        if request != self._views["validation"].pdf_request():
            return
        _generation, report_id, _run_id, page_index, zoom = request
        selected = self._views["validation"].selected_item()
        store_path = selected.store_path if selected is not None else ""
        context = getattr(self._views["validation"], "selection_context", lambda: None)()
        descriptor = (request, context, store_path)
        if descriptor != self.__dict__.get("_validation_pdf_binding") or not self._ui_store_matches(store_path):
            return
        binding = {"store_path": store_path} if store_path else {}

        def work() -> object:
            assert self._services is not None
            return self._services.results.render_report_pdf_page(report_id, page_index=page_index, zoom=zoom, **binding)

        def finish(page: object = None, error: BaseException | None = None) -> None:
            from src.application.api import PdfPreviewError

            current_view = self._views["validation"]
            current_descriptor = (current_view.pdf_request(), getattr(current_view, "selection_context", lambda: None)(), store_path)
            if self._current_view == "validation" and self._ui_store_matches(store_path) and descriptor == current_descriptor and descriptor == self.__dict__.get("_validation_pdf_binding"):
                view = self._views["validation"]
                if error is None:
                    view.render_pdf_page(request, page)
                else:
                    message = str(error) if isinstance(error, PdfPreviewError) else "Die PDF-Vorschau konnte nicht geladen werden. Bitte aktualisieren."
                    view.render_pdf_error(request, message)
            if request != self.__dict__.get("_validation_pdf_pending"):
                self._submit_validation_pdf_preview()

        self._task_runner.submit(
            self.TASK_PDF_PREVIEW,
            work,
            on_success=lambda page: finish(page),
            on_error=lambda error: finish(error=error),
        )

    def _friendly_error_parts(self, error: BaseException | str) -> tuple[str, str]:
        from interfaces.tk.view_models import user_error_dialog_parts

        return user_error_dialog_parts(error)

    def _submit_refresh_task(self, generation: int, view_key: str) -> bool:
        scope = self._refresh_scope()
        write_key = self.__dict__.get("_validation_write_key")
        if write_key is not None and self._task_runner.is_active(write_key):
            self._validation_refresh_pending = (generation, view_key, scope)
            return False
        validation_epoch = self.__dict__.get("_validation_write_epoch", 0)
        identity_epoch = self.__dict__.get("_identity_write_epoch", 0)
        def work() -> dict[str, object]:
            return self._load_view_payload(view_key)

        def on_success(payload: dict[str, object]) -> None:
            self._complete_refresh(generation, view_key, payload=payload, scope=scope, validation_epoch=validation_epoch, identity_epoch=identity_epoch)

        def on_error(exc: BaseException) -> None:
            self._complete_refresh(generation, view_key, error=exc, scope=scope, validation_epoch=validation_epoch, identity_epoch=identity_epoch)

        return self._task_runner.submit(
            self.TASK_REFRESH,
            work,
            on_success=on_success,
            on_error=on_error,
        )

    def _maybe_submit_latest_refresh(self) -> None:
        if getattr(self._task_runner, "shutdown", False):
            return
        if self._task_runner.is_active(self.TASK_REFRESH):
            return
        if not self._require_services():
            return
        if self._current_view == "validation" and (self.__dict__.get("_validation_direct_target") is not None or self.__dict__.get("_validation_direct_request") is not None):
            return
        self._submit_refresh_task(self._refresh_generation, self._current_view)

    def _refresh_scope(self) -> tuple:
        settings = self.__dict__.get("_settings")
        return (self.__dict__.get("_store_generation", 0), self.__dict__.get("_navigation_generation", 0),
                self._store_key(str(getattr(settings, "sqlite_path", "") or "")))

    def _complete_refresh(
        self,
        generation: int,
        view_key: str,
        *,
        payload: dict[str, object] | None = None,
        error: BaseException | None = None,
        scope: tuple | None = None,
        validation_epoch: int | None = None,
        identity_epoch: int | None = None,
    ) -> None:
        if identity_epoch is not None and identity_epoch != self.__dict__.get("_identity_write_epoch", 0):
            self._maybe_submit_latest_refresh()
            return
        if validation_epoch is not None and validation_epoch != self.__dict__.get("_validation_write_epoch", 0):
            # A write reconciles its own fresh queue; an earlier read must not
            # reinstall it. Only a newer navigation/manual refresh is coalesced.
            if generation != self._refresh_generation or view_key != self._current_view or (scope is not None and scope != self._refresh_scope()):
                self._maybe_submit_latest_refresh()
            return
        if view_key != self._current_view or (scope is not None and scope != self._refresh_scope()):
            self._maybe_submit_latest_refresh()
            return
        if generation != self._refresh_generation:
            self._maybe_submit_latest_refresh()
            return
        if view_key == "validation" and (self.__dict__.get("_validation_direct_target") is not None or self.__dict__.get("_validation_direct_request") is not None):
            return
        if error is not None:
            message, details = self._friendly_error_parts(error)
            self._show_error_dialog(self, "Aktualisierung", message, details=details)
            return
        if payload is not None:
            self._apply_view_payload(view_key, payload)

    def refresh_current_view(self) -> None:
        if not self._require_services():
            return
        if self._current_view == "statistics":
            self._open_qc_lots()
            return
        if self._current_view == "validation" and self.__dict__.get("_validation_direct_target") is not None:
            self._begin_direct_validation(self._validation_direct_target, focus=False)
            return
        self._refresh_generation += 1
        generation = self._refresh_generation
        view_key = self._current_view
        if not self._submit_refresh_task(generation, view_key):
            return

    def _load_view_payload(self, view_key: str) -> dict[str, object]:
        from interfaces.tk.view_models import build_dashboard_recent_rows

        assert self._services is not None
        settings = self._services.settings.load()
        store_path = str(Path(settings.sqlite_path).resolve())
        payload: dict[str, object] = {"view": view_key, "settings": settings, "store_path": store_path}
        payload["build_info"] = self._services.settings.get_build_info()
        payload["devices"] = self._services.settings.get_device_inventory()
        validation_cases = self._services.results.list_open_validation_cases(store_path=store_path)
        payload["validation_open_count"] = len(validation_cases)
        if view_key == "dashboard":
            try:
                payload["identity_open_count"] = self._services.rules.get_identity_case_count(store_path=store_path)
            except Exception:
                payload["identity_open_count"] = None
                payload["identity_count_error"] = "Kennungsfälle derzeit nicht lesbar. Bitte unter Änderungen prüfen."
            ingestions = self._services.extraction.list_ingestion_instances()
            reports = self._services.results.list_recent_reports(limit=self._dashboard_report_join_limit, store_path=store_path)
            payload["recent"] = build_dashboard_recent_rows(ingestions, reports)
            payload["watch_summary"] = self._last_watch_summary
            payload["watch_error"] = self._last_watch_error
        elif view_key == "results":
            payload["reports"] = self._services.results.list_recent_reports(store_path=store_path)
        elif view_key == "validation":
            payload["validation_cases"] = validation_cases
        elif view_key == "changes":
            identity_cases = self._services.rules.list_identity_case_items(store_path=store_path)
            payload["identity_cases"] = identity_cases
            payload["identity_open_count"] = sum(not item.completed for item in identity_cases)
        elif view_key == "rules":
            payload["inventory"] = self._services.rules.list_inventory()
        elif view_key == "settings":
            payload["timing"] = self._services.settings.get_watch_timing()
            payload.update(self._load_settings_configuration(store_path))
        elif view_key == "diagnostics":
            payload["diagnoses"] = self._services.extraction.list_job_diagnoses()
            payload["duplicates"] = self._services.results.list_duplicate_candidates(status="pending", store_path=store_path)
        return payload

    def _load_settings_configuration(self, store_path: str) -> dict[str, object]:
        result = {"qc_configuration": None, "qc_assay_names": {}, "qc_configuration_error": ""}
        try:
            state = self._services.settings.get_qc_configuration()
            if self._store_key(state.store_path) != self._store_key(store_path):
                result["qc_configuration_error"] = "Ergebnisspeicher gewechselt. Bitte neu laden."
                return result
            result["qc_configuration"] = state
        except Exception:
            result["qc_configuration_error"] = "Geräte und Prüfprofile konnten nicht geladen werden. Bitte neu laden."
            return result
        try:
            names = {}
            for item in self._services.rules.list_inventory(kind="active"):
                key = str(getattr(item, "assay_key", "") or "")
                name = str(getattr(item, "assay_name", "") or "").strip()
                if key and name:
                    ids = getattr(item, "manufacturer_keys", (key,))
                    for identifier in ids:
                        names.setdefault(identifier, set()).add(name + (" · " + identifier if len(ids) > 1 else ""))
            result["qc_assay_names"] = {key: next(iter(values)) for key, values in names.items() if len(values) == 1}
        except Exception:
            result["qc_configuration_error"] = "Assaynamen konnten nicht geladen werden. Prüfprofile bleiben an ihre Kennungen gebunden."
        return result

    def _apply_view_payload(self, view_key: str, payload: dict[str, object]) -> None:
        from interfaces.tk.desktop_theme import APP_TITLE

        settings = payload["settings"]
        self._accept_settings_snapshot(settings)
        store_path = str(payload.get("store_path") or getattr(settings, "sqlite_path", "") or "")
        if "_view_store_paths" not in self.__dict__:
            self._view_store_paths = {}
        self._view_store_paths[view_key] = store_path
        self._device_inventory = payload["devices"]
        self._render_import_device_context(settings, self._device_inventory)
        if isinstance(payload.get("build_info"), dict):
            version = str(payload["build_info"].get("version") or "UNKNOWN")
            self.title(f"{APP_TITLE} · Version {version if version != 'UNKNOWN' else 'unbekannt'}")
        self._set_validation_badge(int(payload.get("validation_open_count") or 0))
        if "identity_open_count" in payload:
            self._set_changes_badge(payload["identity_open_count"])
        if view_key == "dashboard":
            dashboard = self._views["dashboard"]
            dashboard.render_open_case_count(int(payload.get("validation_open_count") or 0))
            dashboard.render_watch_settings(settings)
            dashboard.render_recent_rows(payload.get("recent", ()))
            summary = payload.get("watch_summary")
            error = str(payload.get("watch_error") or "")
            if isinstance(summary, self._WatchCycleSummary) or summary is None:
                dashboard.render_watch_session_summary(summary, error=error)
            if payload.get("identity_count_error"):
                dashboard.set_activity_message(payload["identity_count_error"])
        elif view_key == "results":
            self._views["results"].render_report_list(payload.get("reports", ()), store_path=store_path)
        elif view_key == "validation":
            validation = self._views["validation"]
            validation.set_default_operator_initials(str(getattr(settings, "operator_initials", "") or ""))
            validation.render_cases(payload.get("validation_cases", ()))
        elif view_key == "changes":
            self._views["changes"].render_cases(payload.get("identity_cases", ()), store_path=store_path)
        elif view_key == "rules":
            rules_view = self._views["rules"]
            rules_view.bind_editor(self._services.rules, self.project_root)
            rules_view.render_inventory(payload.get("inventory", ()))
        elif view_key == "settings":
            devices = getattr(payload["devices"], "devices", ())
            self._device_label_map = {
                item.choice_label: item.device_id for item in devices
            }
            self._views["settings"].render_settings(
                settings,
                devices=devices,
                timing=payload["timing"],
            )
            self._views["settings"].render_qc_configuration(payload.get("qc_configuration"),
                assay_names=payload.get("qc_assay_names", {}), error=str(payload.get("qc_configuration_error") or ""))
        elif view_key == "diagnostics":
            self._views["diagnostics"].render_diagnoses(payload.get("diagnoses", ()))
            self._views["diagnostics"].render_duplicates(payload.get("duplicates", ()), store_path=store_path)
            self._views["diagnostics"].render_candidates(())

    def _render_import_device_context(self, settings: object, inventory: object) -> None:
        from interfaces.tk.view_models import import_device_label

        label = import_device_label(settings, inventory)
        if self.__dict__.get("_header_device") is not None:
            self._header_device.configure(text=f"Importgerät: {label}")
        self._views["dashboard"].render_import_device(label)

    def _drain_processing_queue(self) -> tuple[ProcessingOutcome, ...]:
        assert self._services is not None
        outcomes: list[ProcessingOutcome] = []
        while True:
            outcome = self._services.extraction.process_next()
            if not outcome.processed:
                break
            outcomes.append(outcome)
        return tuple(outcomes)

    def _submit_processing(
        self,
        *,
        activity_message: str,
        work: object,
        on_success: object,
        on_error: object | None = None,
    ) -> bool:
        dashboard = self._views["dashboard"]

        def wrapped_work() -> object:
            return work()

        def wrapped_success(result: object) -> None:
            dashboard.set_processing_busy(False)
            dashboard.set_activity_message("Bereit.")
            self._refresh_changes_count()
            on_success(result)

        def wrapped_error(exc: BaseException) -> None:
            dashboard.set_processing_busy(False)
            dashboard.set_activity_message("Bereit.")
            handler = on_error or self._show_task_error
            handler(exc)

        dashboard.set_processing_busy(True)
        dashboard.set_activity_message(activity_message)
        submitted = self._task_runner.submit(
            self.TASK_PROCESSING,
            wrapped_work,
            on_success=wrapped_success,
            on_error=wrapped_error,
        )
        if not submitted:
            dashboard.set_processing_busy(False)
            dashboard.set_activity_message("Verarbeitung läuft bereits – bitte warten.")
        return submitted

    def _pick_and_process_pdfs(self) -> None:
        from interfaces.tk.view_models import build_batch_file_statuses

        if not self._require_services():
            return
        paths = filedialog.askopenfilenames(
            parent=self,
            title="PDF-Berichte auswählen",
            filetypes=[("PDF", "*.pdf"), ("Alle Dateien", "*.*")],
        )
        if not paths:
            return
        selected = tuple(str(path) for path in paths)

        def work() -> tuple[object, tuple[ProcessingOutcome, ...]]:
            summary = self._services.extraction.enqueue_manual_pdfs(selected)
            outcomes = self._drain_processing_queue()
            return summary, outcomes

        def on_success(result: tuple[object, tuple[ProcessingOutcome, ...]]) -> None:
            summary, processing_outcomes = result
            statuses = build_batch_file_statuses(summary.outcomes, processing_outcomes)
            self._views["dashboard"].render_batch_statuses(statuses)
            self.refresh_current_view()

        self._submit_processing(
            activity_message=f"{len(selected)} Datei(en) werden verarbeitet …",
            work=work,
            on_success=on_success,
        )

    def _open_selected_dashboard_report(self) -> None:
        report_id = self._views["dashboard"].selected_report_id()
        if report_id:
            self._open_report_from_dashboard(report_id)

    def _open_report_from_dashboard(self, report_id: str) -> None:
        if not self._require_services():
            return
        store = self.__dict__.get("_view_store_paths", {}).get("dashboard", "")
        if not store or not self._ui_store_matches(store):
            self._show_info_dialog(self, "Ergebnisse", "Der angezeigte Ergebnisspeicher ist nicht mehr aktuell. Bitte aktualisieren.")
            return
        self.show_view("results", refresh=False)
        self._start_report_detail(report_id, store, selected_guard=False)

    def _open_selected_report(self) -> None:
        if not self._require_services():
            return
        results = self._views["results"]
        report_id, store = results.selected_report_descriptor()
        if not report_id:
            self._show_info_dialog(self, "Ergebnisse", "Bitte einen Bericht auswählen.")
            return
        if not store or not self._ui_store_matches(store):
            self._show_info_dialog(self, "Ergebnisse", "Der angezeigte Ergebnisspeicher ist nicht mehr aktuell. Bitte aktualisieren.")
            return
        self._start_report_detail(report_id, store, selected_guard=True)

    def _start_report_detail(self, report_id: str, store_path: str, *, selected_guard: bool) -> None:
        self._report_detail_generation = self.__dict__.get("_report_detail_generation", 0) + 1
        self._report_detail_request = (self._report_detail_generation, self._refresh_scope(), report_id, store_path, selected_guard)
        self._submit_report_detail()

    def _report_request_current(self, request: tuple) -> bool:
        _generation, scope, report_id, store_path, selected_guard = request
        if self._current_view != "results" or scope != self._refresh_scope() or not self._ui_store_matches(store_path):
            return False
        return not selected_guard or self._views["results"].selected_report_descriptor() == (report_id, store_path)

    def _submit_report_detail(self) -> None:
        request = self.__dict__.get("_report_detail_request")
        if request is None or not self._report_request_current(request):
            return
        _generation, _scope, report_id, store_path, _selected_guard = request
        key = f"report-detail-{report_id}"
        if self._task_runner.is_active(key):
            return

        def work() -> object:
            if request != self.__dict__.get("_report_detail_request") or not self._ui_store_matches(store_path):
                return None
            return self._services.results.get_report_detail(report_id, store_path=store_path)

        def finish(detail=None, error=None):
            if request == self.__dict__.get("_report_detail_request"):
                self._report_detail_request = None
                if self._report_request_current(request):
                    if error is not None:
                        self._show_task_error(error)
                    elif detail is None:
                        self._show_error_dialog(self, "Ergebnisse", "Bericht nicht gefunden.")
                    elif detail.report_id != report_id or self._store_key(detail.store_path) != self._store_key(store_path):
                        self._show_error_dialog(self, "Ergebnisse", "Der geladene Bericht passt nicht zur Auswahl. Bitte aktualisieren.")
                    else:
                        self._apply_report_detail(self._views["results"], detail)
            if self.__dict__.get("_report_detail_request") is not None:
                self._submit_report_detail()

        self._task_runner.submit(
            key,
            work,
            on_success=lambda detail: finish(detail=detail),
            on_error=lambda error: finish(error=error),
        )

    def _apply_report_detail(self, results: object, detail: object) -> None:
        results.render_report_detail(detail)
        results.show_detail()

    def _ui_store_matches(self, store_path: str) -> bool:
        if not store_path:
            return True
        settings = self.__dict__.get("_settings")
        current = str(getattr(settings, "sqlite_path", "") or "")
        return bool(current) and self._store_key(current) == self._store_key(store_path)

    @staticmethod
    def _store_key(path: str) -> str:
        return os.path.normcase(str(Path(path).resolve())) if path else ""

    def _accept_settings_snapshot(self, settings: object) -> bool:
        previous = self._store_key(str(getattr(self.__dict__.get("_settings"), "sqlite_path", "") or ""))
        current = self._store_key(str(getattr(settings, "sqlite_path", "") or ""))
        self._settings = settings
        changed = bool(previous and current and previous != current)
        if changed:
            self._store_generation = self.__dict__.get("_store_generation", 0) + 1
            self._refresh_generation += 1
            self._report_detail_generation = self.__dict__.get("_report_detail_generation", 0) + 1
            self._report_detail_request = None
            self._validation_direct_target = None
            self._validation_direct_request = None
            self._validation_pdf_pending = None
            self._validation_pdf_binding = None
            self._validation_refresh_pending = None
            self._view_store_paths = {}
            self._device_inventory = None
            self._qc_configuration_generation = self.__dict__.get("_qc_configuration_generation", 0) + 1
            settings_view = self._views["settings"]
            if hasattr(settings_view, "invalidate_qc_configuration"):
                settings_view.invalidate_qc_configuration()
            self._views["results"].invalidate_store_context()
            self._views["validation"].invalidate_store_context()
            diagnostics = self._views["diagnostics"]
            if hasattr(diagnostics, "invalidate_store_context"):
                diagnostics.invalidate_store_context()
            rules_view = self._views["rules"]
            if hasattr(rules_view, "invalidate_context"):
                rules_view.invalidate_context()
            dashboard = self._views["dashboard"]
            dashboard.render_recent_rows(())
            dashboard.render_open_case_count(None)
            dashboard.render_import_device("Wird neu geladen …")
            dashboard.set_activity_message("Ergebnisspeicher gewechselt. Bitte aktualisieren.")
            if self.__dict__.get("_header_device") is not None:
                self._header_device.configure(text="Importgerät wird neu geladen …")
            self._set_validation_badge(None)
            self._set_changes_badge(None)
            if "changes" in self._views:
                self._views["changes"].invalidate_store_context()
        return changed

    def _capture_validation_context(self, view: object, item: object) -> tuple:
        return (self.__dict__.get("_navigation_generation", 0),
                getattr(view, "selection_context", lambda: None)(), item.store_path,
                self.__dict__.get("_store_generation", 0))

    def _validation_context_current(self, view: object, context: tuple) -> bool:
        navigation, selection, store, store_generation = context
        return (self._current_view == "validation" and navigation == self.__dict__.get("_navigation_generation", 0)
                and store_generation == self.__dict__.get("_store_generation", 0)
                and self._ui_store_matches(store) and selection == getattr(view, "selection_context", lambda: None)())

    def _validation_write_store_current(self, context: tuple) -> bool:
        return context[3] == self.__dict__.get("_store_generation", 0) and self._ui_store_matches(context[2])

    def _begin_validation_write(self, view: object, key: str) -> bool:
        pending = self.__dict__.get("_validation_write_key")
        if pending is not None and self._task_runner.is_active(pending):
            self._show_info_dialog(self, "Prüfplatz", "Eine Änderung wird bereits gespeichert. Bitte kurz warten.")
            return False
        self._validation_write_key = key
        self._validation_write_epoch = self.__dict__.get("_validation_write_epoch", 0) + 1
        getattr(view, "set_reanalysis_busy", lambda _busy: None)(True)
        return True

    def _finish_validation_write(self, view: object) -> None:
        self._validation_write_key = None
        self._validation_write_epoch = self.__dict__.get("_validation_write_epoch", 0) + 1
        getattr(view, "set_reanalysis_busy", lambda _busy: None)(False)
        self._submit_direct_validation()
        pending = self.__dict__.get("_validation_refresh_pending")
        self._validation_refresh_pending = None
        if pending == (self._refresh_generation, self._current_view, self._refresh_scope()):
            self._maybe_submit_latest_refresh()

    def _open_selected_validation(self) -> None:
        if not self._require_services():
            return
        target = self._views["results"].selected_validation_target()
        if target is None or not target[2]:
            self._show_info_dialog(self, "Prüfplatz", "Bitte eine Messung mit bekanntem Ergebnisspeicher auswählen und gegebenenfalls aktualisieren.")
            return
        self.show_view("validation", refresh=False)
        self._begin_direct_validation(target)

    def _validation_queue_selected(self) -> None:
        self._validation_direct_target = None
        self._validation_direct_request = None
        self._validation_navigation_generation = self.__dict__.get("_validation_navigation_generation", 0) + 1

    def _begin_direct_validation(self, target: tuple, *, focus: bool = True) -> None:
        self._validation_navigation_generation = self.__dict__.get("_validation_navigation_generation", 0) + 1
        self._refresh_generation += 1
        self._validation_direct_target = target
        self._validation_direct_request = (self._validation_navigation_generation, target)
        view = self._views["validation"]
        view.begin_direct_loading(focus=focus)
        view.set_default_operator_initials(str(getattr(self._settings, "operator_initials", "") or ""))
        self._submit_direct_validation()

    def _submit_direct_validation(self) -> None:
        request = self.__dict__.get("_validation_direct_request")
        if request is None or self._current_view != "validation" or self._task_runner.is_active("validation-direct"):
            return
        write_key = self.__dict__.get("_validation_write_key")
        if write_key is not None and self._task_runner.is_active(write_key):
            return
        validation_epoch = self.__dict__.get("_validation_write_epoch", 0)
        _generation, target = request
        report_id, run_id, store_path, token = target

        def work():
            from src.application.api import ValidationConflictError

            case = self._services.results.get_validation_case(report_id, run_id, store_path=store_path)
            if case.report_id != report_id or case.run_id != run_id or self._store_key(case.store_path) != self._store_key(store_path) or (token and case.selection_token != token):
                raise ValidationConflictError("Das Ergebnis wurde geändert. Bitte die Ergebnisse aktualisieren.")
            return case, self._services.results.list_open_validation_cases(store_path=store_path)

        def finish(result=None, error=None):
            if request == self.__dict__.get("_validation_direct_request") and self._current_view == "validation":
                if validation_epoch != self.__dict__.get("_validation_write_epoch", 0):
                    self._submit_direct_validation()
                    return
                if error is None and self._ui_store_matches(store_path):
                    case, items = result
                    self._validation_direct_target = (case.report_id, case.run_id, case.store_path, case.selection_token)
                    self._validation_direct_request = None
                    self._views["validation"].render_cases(items, direct_case=case)
                    self._set_validation_badge(len(items))
                else:
                    self._validation_direct_request = None
                    self._validation_direct_target = None
                    self._validation_pdf_pending = None
                    self._validation_pdf_binding = None
                    self._views["validation"].end_direct_loading("Die Messung konnte nicht geladen werden. Bitte aktualisieren.")
                    if error is not None:
                        self._show_task_error(error)
            if request != self.__dict__.get("_validation_direct_request"):
                self._submit_direct_validation()

        self._task_runner.submit("validation-direct", work, on_success=lambda result: finish(result=result), on_error=lambda error: finish(error=error))

    def _set_validation_badge(self, count: int | None) -> None:
        badge = getattr(self, "_validation_badge", None)
        if badge is not None:
            badge.set_status("–" if count is None else str(max(0, int(count))), kind="warning" if count else "neutral" if count is None else "good")

    def _set_changes_badge(self, count: int | None) -> None:
        badge = self.__dict__.get("_changes_badge")
        if badge is not None:
            badge.set_status("–" if count is None else str(max(0, count)), kind="warning" if count else "neutral")

    def _refresh_changes_count(self) -> None:
        if not self._require_services():
            return
        store_path = str(getattr(self.__dict__.get("_settings"), "sqlite_path", "") or "")
        generation = self.__dict__.get("_store_generation", 0)
        def finish(count):
            if generation == self.__dict__.get("_store_generation", 0) and self._ui_store_matches(store_path):
                self._set_changes_badge(count)
        self._task_runner.submit("changes-count", lambda: self._services.rules.get_identity_case_count(store_path=store_path),
            on_success=finish, on_error=lambda _error: finish(None))

    def _identity_selection_current(self, scope, descriptor) -> bool:
        return (self._current_view == "changes" and scope == self._refresh_scope()
                and descriptor == self._views["changes"].selection_context())

    def _confirm_identity_case(self, initialization: str) -> None:
        self._open_identity_editor(initialization)

    def _open_identity_editor(self, initialization=None) -> None:
        if not self._require_services() or self._task_runner.is_active("identity-case-editor"):
            return
        view = self._views["changes"]
        item, candidate, source = view.selected_case(), view.selected_candidate(), view.selected_source()
        if item is None or not self._ui_store_matches(item.store_path):
            return
        scope, descriptor = self._refresh_scope(), view.selection_context()
        if initialization is not None:
            if candidate is None:
                view.set_feedback("Bitte den bisherigen Assay ausdrücklich auswählen.")
                return
            if not self._show_confirm_dialog(self, "Herstellerkennung zuordnen",
                f"Neue Kennung {item.assay_key} zu {candidate.assay_name} ({candidate.assay_key}) zuordnen?\n\n"
                + ("Ein eigenes Regelwerk als Kopie anlegen." if initialization == "copy" else "Ein eigenes, leeres Regelwerk beginnen.")
                + "\nDie bisherige Regel und historische Ergebnisse bleiben unverändert. Prüfung und Aktivierung erfolgen danach ausdrücklich."):
                return
        if not self._identity_selection_current(scope, descriptor):
            return
        self._identity_write_epoch = self.__dict__.get("_identity_write_epoch", 0) + 1
        view.set_busy(True)
        context = {"case_id": item.case_id, "store_path": item.store_path, "identity_token": item.identity_token,
                   "assay_key": item.assay_key, "store_generation": self.__dict__.get("_store_generation", 0)}

        def work():
            if not self._identity_selection_current(scope, descriptor):
                return None
            if initialization is not None:
                self._services.rules.confirm_identity_case(item.case_id, store_path=item.store_path,
                    expected_identity_token=item.identity_token, source_assay_key=candidate.assay_key,
                    expected_rule_sha256=candidate.rule_sha256, initialization=initialization, assay_name=candidate.assay_name)
            payload = self._services.rules.get_identity_editor_context(item.case_id, store_path=item.store_path,
                expected_identity_token=item.identity_token, source_id=source.source_id if source else "")
            payload["identity_cases"] = self._services.rules.list_identity_case_items(store_path=item.store_path)
            return payload

        def finish(payload=None, error=None):
            view.set_busy(False)
            self._identity_write_epoch = self.__dict__.get("_identity_write_epoch", 0) + 1
            if context["store_generation"] != self.__dict__.get("_store_generation", 0) or not self._ui_store_matches(item.store_path):
                return
            current = self._identity_selection_current(scope, descriptor)
            if payload is not None:
                view.render_cases(payload["identity_cases"], store_path=item.store_path)
                self._set_changes_badge(sum(not case.completed for case in payload["identity_cases"]))
            if not current:
                return
            if error is not None:
                self._show_task_error(error)
                return
            rules_view = self._views["rules"]
            rules_view.bind_editor(self._services.rules, self.project_root)
            self.show_view("rules", refresh=False)
            rules_view.open_identity_draft(payload, context=context, on_activated=self._identity_rule_activated)

        if not self._task_runner.submit("identity-case-editor", work,
            on_success=lambda payload: finish(payload=payload), on_error=lambda error: finish(error=error)):
            view.set_busy(False)

    def _open_identity_pdf(self) -> None:
        view = self._views["changes"]
        item, source = view.selected_case(), view.selected_source()
        if not self._require_services() or item is None or source is None or not self._ui_store_matches(item.store_path):
            return
        scope, descriptor = self._refresh_scope(), view.selection_context()
        def work():
            if not self._identity_selection_current(scope, descriptor):
                return ""
            return self._services.rules.open_identity_pdf(item.case_id, source.source_id, store_path=item.store_path)
        self._task_runner.submit("identity-case-pdf", work, on_success=lambda _path: None,
            on_error=lambda error: self._show_task_error(error) if self._identity_selection_current(scope, descriptor) else None)

    def _identity_rule_activated(self, context) -> None:
        current = self._views["rules"]._identity_context
        if (self._current_view == "rules" and current is not None and all(context.get(key) == value for key, value in current.items())
                and context["store_generation"] == self.__dict__.get("_store_generation", 0)
                and self._ui_store_matches(context["store_path"])):
            self._start_identity_retry(context)

    def _retry_identity_case(self) -> None:
        view = self._views["changes"]
        item = view.selected_case()
        if item is None or not item.can_retry or not self._ui_store_matches(item.store_path):
            return
        self._start_identity_retry({"case_id": item.case_id, "store_path": item.store_path,
            "identity_token": item.identity_token, "store_generation": self.__dict__.get("_store_generation", 0)})

    def _start_identity_retry(self, context) -> None:
        if not self._require_services() or self._task_runner.is_active("identity-case-retry"):
            return
        view = self._views["changes"]
        navigation, previous = self.__dict__.get("_navigation_generation", 0), self._current_view
        self._identity_write_epoch = self.__dict__.get("_identity_write_epoch", 0) + 1
        view.set_busy(True)

        def work():
            if context["store_generation"] != self.__dict__.get("_store_generation", 0) or not self._ui_store_matches(context["store_path"]):
                return None
            return self._services.rules.retry_identity_case(context["case_id"], store_path=context["store_path"],
                expected_identity_token=context["identity_token"])

        def finish(result=None, error=None):
            from src.application.api import friendly_processing_message

            view.set_busy(False)
            self._identity_write_epoch = self.__dict__.get("_identity_write_epoch", 0) + 1
            if context["store_generation"] != self.__dict__.get("_store_generation", 0) or not self._ui_store_matches(context["store_path"]):
                return
            current = navigation == self.__dict__.get("_navigation_generation", 0) and previous == self._current_view
            if result is not None:
                view.render_cases(result.cases, store_path=context["store_path"])
                self._set_changes_badge(sum(not case.completed for case in result.cases))
                notes = [friendly_processing_message(message) for _job_id, message in result.errors]
                notes.extend(friendly_processing_message(item.message) for item in result.outcomes if item.queue_status == "FAILED")
                view.set_feedback("\n".join(dict.fromkeys(notes)) if notes else "Betroffene Importaufträge wurden geprüft; der Fallstatus zeigt das tatsächliche Ergebnis.")
            elif current:
                self._show_task_error(error)
            if current and previous == "rules" and result is not None:
                self.show_view("changes", refresh=False)

        if not self._task_runner.submit("identity-case-retry", work,
            on_success=lambda result: finish(result=result), on_error=lambda error: finish(error=error)):
            view.set_busy(False)

    def _save_pending_validation(self) -> None:
        if not self._require_services():
            return
        validation = self._views["validation"]
        item = validation.selected_item()
        if item is None:
            self._show_info_dialog(self, "Validierung", "Bitte eine offene Messung auswaehlen.")
            return
        if not item.store_path or not self._ui_store_matches(item.store_path):
            self._show_info_dialog(self, "Validierung", "Der Ergebnisspeicher passt nicht zur angezeigten Messung. Bitte aktualisieren.")
            return
        if item.validation_ambiguous:
            self._show_info_dialog(self, "Validierung", "Die Validierungshistorie ist nicht eindeutig.")
            return
        if item.comparison or item.missing_fields or item.revision_error or item.activation_blocked_reason:
            self._show_info_dialog(self, "Validierung", "Bitte zuerst den Vergleich oder die Nacharbeit abschliessen.")
            return
        initials = str(validation.validation_initials() or "").strip()
        if not initials:
            self._show_info_dialog(self, "Validierung", "Bitte Initialen fuer die Validierung angeben.")
            return
        comment = str(validation.validation_comment() or "").strip()
        correct = item.current_validation is not None
        if correct and not self._show_confirm_dialog(self, "Validierung korrigieren",
                "Die bisherige Validierung bleibt erhalten. Eine neue Korrektur wird mit Verweis auf den bisherigen Stand gespeichert. Jetzt ausdrücklich korrigieren?"):
            return
        context = self._capture_validation_context(validation, item)
        next_id = getattr(validation, "next_visible_run_id", lambda: None)() if not correct else None
        binding = {}
        if item.selection_token or item.store_path:
            binding = {"expected_selection_token": item.selection_token or None, "store_path": item.store_path or None, "request_id": uuid.uuid4().hex}
        key = f"validation-{item.report_id}-{item.run_id}"
        if not self._begin_validation_write(validation, key):
            return

        def work() -> tuple[object, object, object]:
            assert self._services is not None
            if not self._validation_write_store_current(context):
                from src.application.api import ValidationConflictError
                raise ValidationConflictError("result_store_changed")
            action = self._services.results.correct_report_run if correct else self._services.results.validate_report_run
            saved = action(item.report_id, item.run_id, initials, comment, **binding)
            store_binding = {"store_path": item.store_path} if item.store_path else {}
            items = self._services.results.list_open_validation_cases(**store_binding)
            case = self._services.results.get_validation_case(item.report_id, item.run_id, store_path=item.store_path) if correct else None
            return saved, items, case

        def on_success(result: tuple[object, object, object]) -> None:
            saved, items, *cases = result
            self._finish_validation_write(validation)
            if not self._validation_write_store_current(context):
                return
            self._set_validation_badge(len(items))
            if not self._validation_context_current(validation, context):
                validation.reconcile_cases(items)
                return
            validation.clear_comment()
            case = cases[0] if cases else None
            if correct and case is not None:
                validation.render_cases(items, direct_case=case)
                self._validation_direct_target = (case.report_id, case.run_id, case.store_path, case.selection_token)
            else:
                self._validation_direct_target = None
                self._validation_direct_request = None
                validation.render_cases(items, preferred_run_id=next_id, advance=True)

        def on_error(exc: BaseException) -> None:
            self._finish_validation_write(validation)
            if self._validation_context_current(validation, context):
                self._show_task_error(exc)

        self._task_runner.submit(key, work, on_success=on_success, on_error=on_error)

    def _reanalyze_validation_cases(self) -> None:
        if not self._require_services():
            return
        view = self._views["validation"]
        cases = view.selected_items()
        initials = str(view.validation_initials() or "").strip()
        if not cases or not initials:
            self._show_info_dialog(self, "Neuanalyse", "Bitte Messungen auswaehlen und Initialen angeben.")
            return
        key = "validation-reanalysis"
        request_id = uuid.uuid4().hex
        focused = view.selected_item()
        if focused is None or any(not item.store_path or not self._ui_store_matches(item.store_path) for item in cases):
            self._show_info_dialog(self, "Neuanalyse", "Der Ergebnisspeicher passt nicht zur Auswahl. Bitte aktualisieren.")
            return
        context = self._capture_validation_context(view, focused)
        direct = getattr(view, "is_direct_case", lambda: False)()
        store_binding = {"store_path": focused.store_path} if focused.store_path else {}
        if not self._begin_validation_write(view, key):
            return

        def work():
            if not self._validation_write_store_current(context):
                from src.application.api import ValidationConflictError
                raise ValidationConflictError("result_store_changed")
            result = self._services.results.reanalyze_selected_cases(cases, initials, request_id=request_id)
            items = self._services.results.list_open_validation_cases(**store_binding)
            case = self._services.results.get_validation_case(focused.report_id, focused.run_id, store_path=focused.store_path) if direct else None
            return result, items, case

        def success(result):
            batch, items, *direct_cases = result
            self._finish_validation_write(view)
            if not self._validation_write_store_current(context):
                return
            self._set_validation_badge(len(items))
            if not self._validation_context_current(view, context):
                view.reconcile_cases(items)
                return
            case = direct_cases[0] if direct_cases else None
            if case is not None:
                view.render_cases(items, direct_case=case)
                self._validation_direct_target = (case.report_id, case.run_id, case.store_path, case.selection_token)
            else:
                view.render_cases(items)
            failed = [f"Messung {item.run_id}: {item.error}" for item in batch.items if item.error]
            if failed:
                self._show_info_dialog(self, "Nacharbeit erforderlich", "\n\n".join(failed))

        def error(exc):
            self._finish_validation_write(view)
            if self._validation_context_current(view, context):
                self._show_task_error(exc)

        self._task_runner.submit(key, work, on_success=success, on_error=error)

    def _choose_validation_result(self, action: str) -> None:
        if not self._require_services():
            return
        view = self._views["validation"]
        case = view.selected_item()
        initials = str(view.validation_initials() or "").strip()
        if case is None or case.comparison is None or not initials:
            self._show_info_dialog(self, "Ergebnis auswaehlen", "Bitte einen aktuellen Vergleich auswaehlen und Initialen angeben.")
            return
        if not case.store_path or not self._ui_store_matches(case.store_path):
            self._show_info_dialog(self, "Ergebnis auswaehlen", "Der Ergebnisspeicher passt nicht zur Messung. Bitte aktualisieren.")
            return
        key = f"validation-choice-{case.run_id}"
        request_id = uuid.uuid4().hex
        comment = str(view.validation_comment() or "").strip()
        context = self._capture_validation_context(view, case)
        direct = getattr(view, "is_direct_case", lambda: False)()
        store_binding = {"store_path": case.store_path} if case.store_path else {}
        if not self._begin_validation_write(view, key):
            return

        def work():
            if not self._validation_write_store_current(context):
                from src.application.api import ValidationConflictError
                raise ValidationConflictError("result_store_changed")
            self._services.results.choose_reanalysis_result(case, action, initials, request_id=request_id, note=comment)
            items = self._services.results.list_open_validation_cases(**store_binding)
            current = self._services.results.get_validation_case(case.report_id, case.run_id, store_path=case.store_path) if direct else None
            return items, current

        def success(result):
            items, current = result
            self._finish_validation_write(view)
            if not self._validation_write_store_current(context):
                return
            self._set_validation_badge(len(items))
            if not self._validation_context_current(view, context):
                view.reconcile_cases(items)
                return
            if current is not None:
                view.render_cases(items, direct_case=current)
                self._validation_direct_target = (current.report_id, current.run_id, current.store_path, current.selection_token)
            else:
                view.render_cases(items)
            view.clear_comment()

        def error(exc):
            self._finish_validation_write(view)
            if self._validation_context_current(view, context):
                self._show_task_error(exc)

        self._task_runner.submit(key, work, on_success=success, on_error=error)

    def _open_validation_pdf(self) -> None:
        if not self._require_services():
            return
        item = self._views["validation"].selected_item()
        if item is None:
            self._show_info_dialog(self, "PDF", "Bitte eine offene Messung auswaehlen.")
            return
        if not item.store_path or not self._ui_store_matches(item.store_path):
            self._show_info_dialog(self, "PDF", "Der Ergebnisspeicher passt nicht zur Messung. Bitte aktualisieren.")
            return
        view = self._views["validation"]
        context = self._capture_validation_context(view, item)

        def work() -> str:
            assert self._services is not None
            if not self._validation_context_current(view, context):
                return ""
            return self._services.results.open_report_pdf(item.report_id, store_path=item.store_path)

        self._task_runner.submit(
            f"open-pdf-{item.report_id}",
            work,
            on_success=lambda _path: None,
            on_error=lambda exc: self._show_task_error(exc) if self._validation_context_current(view, context) else None,
        )

    def _show_results_list(self) -> None:
        self._report_detail_request = None
        self._report_detail_generation = self.__dict__.get("_report_detail_generation", 0) + 1
        self._views["results"].show_list()

    def _pick_pdf_search_path(self):
        folder = messagebox.askyesnocancel("PDF wiederfinden", "In einem Ordner einschließlich Unterordnern suchen?\n\nJa: Ordner wählen · Nein: konkrete PDF wählen", parent=self)
        if folder is None:
            return ""
        return (filedialog.askdirectory(parent=self, title="Ordner nach exaktem PDF-SHA durchsuchen") if folder else
                filedialog.askopenfilename(parent=self, title="Original-PDF wiederfinden", filetypes=[("PDF", "*.pdf")]))

    def _find_report_pdf(self):
        if not self._require_services():
            return
        view = self._views["results"]
        descriptor = view.current_detail_descriptor()
        report_id, store = descriptor
        if not report_id or not store or not self._ui_store_matches(store):
            return
        scope = self._refresh_scope()
        path = self._pick_pdf_search_path()
        if not path:
            return
        def current():
            return scope == self._refresh_scope() and self._ui_store_matches(store) and view.current_detail_descriptor() == descriptor
        def work():
            if not current():
                raise ValueError("Auswahl oder Ergebnisspeicher geändert. Bitte neu wählen.")
            return self._services.results.find_report_pdf(report_id, path, store_path=store, context_guard=current)
        self._task_runner.submit("report-pdf-find", work,
            on_success=lambda _path: self._start_report_detail(report_id, store, selected_guard=False) if current() else None,
            on_error=lambda exc: self._show_task_error(exc) if current() else None)

    def _find_identity_pdf(self):
        if not self._require_services():
            return
        view = self._views["changes"]
        item, source = view.selected_case(), view.selected_source()
        if item is None or source is None or not self._ui_store_matches(item.store_path):
            return
        scope, descriptor = self._refresh_scope(), view.selection_context()
        path = self._pick_pdf_search_path()
        if not path:
            return
        def work():
            if not self._identity_selection_current(scope, descriptor):
                raise ValueError("Fallauswahl geändert. Bitte neu wählen.")
            return self._services.rules.find_identity_pdf(item.case_id, source.source_id, path,
                store_path=item.store_path, expected_identity_token=item.identity_token,
                context_guard=lambda: self._identity_selection_current(scope, descriptor))
        self._task_runner.submit("identity-pdf-find", work,
            on_success=lambda _path: self.refresh_current_view() if self._identity_selection_current(scope, descriptor) else None,
            on_error=lambda exc: self._show_task_error(exc) if self._identity_selection_current(scope, descriptor) else None)

    def _open_monthly_archive(self):
        if not self._require_services():
            return
        from interfaces.tk.widgets.monthly_archive_dialog import MonthlyArchiveDialog
        store = self._settings.sqlite_path
        store_generation = self.__dict__.get("_store_generation", 0)
        def valid():
            return self.__dict__.get("_store_generation", 0) == store_generation and self._ui_store_matches(store)
        def preview(dialog, cutoff, assignments, exceptions):
            generation = dialog.generation
            dialog.set_busy(True, "Dateien und echte Import-/Validierungsnachweise werden geprüft …")
            def work():
                if not valid():
                    raise ValueError("Ergebnisspeicher geändert. Dialog bitte neu öffnen.")
                return self._services.results.preview_monthly_archive(cutoff=cutoff, store_path=store,
                    res_assignments=assignments, without_res=exceptions, context_guard=lambda: valid() and not dialog.closed)
            def done(plan=None, error=None):
                if not dialog.winfo_exists():
                    return
                dialog.set_busy(False)
                if not valid() or dialog.generation != generation:
                    dialog._details.configure(text="Auswahl geändert. Bitte Vorschau neu prüfen.")
                elif error:
                    dialog._details.configure(text=str(error))
                else:
                    dialog.render_preview(plan)
            if not self._task_runner.submit("monthly-archive-preview", work,
                on_success=lambda plan: done(plan=plan), on_error=lambda exc: done(error=exc)):
                dialog.set_busy(False, "Eine Prüfung läuft bereits. Bitte danach erneut versuchen.")
        def commit(dialog, plan, selected, assignments, exceptions, initials):
            dialog.set_busy(True, "Ausgewählte Gruppen werden zuerst vollständig kopiert und geprüft …", write=True)
            def work():
                if not valid():
                    raise ValueError("Ergebnisspeicher geändert. Dialog bitte neu öffnen.")
                return self._services.results.commit_monthly_archive(plan, selected_group_ids=selected,
                    res_assignments=assignments, without_res=exceptions, operator_initials=initials, context_guard=lambda: valid() and not dialog.closed)
            def done(result=None, error=None):
                if not dialog.winfo_exists():
                    return
                dialog.set_busy(False, str(error) if error else f"{len(result)} Gruppe(n) vollständig archiviert. Neue Vorschau möglich.")
                dialog._invalidate()
                if valid() and self._current_view == "results":
                    self.refresh_current_view()
            if not self._task_runner.submit("monthly-archive-commit", work,
                on_success=lambda result: done(result=result), on_error=lambda exc: done(error=exc)):
                dialog.set_busy(False, "Ein Ablagevorgang läuft bereits. Bitte dessen Abschluss abwarten.")
        def recover(dialog):
            if not self._show_confirm_dialog(dialog, "Wiederaufnahme", "Nur bereits bestätigte Archivvorgänge anhand ihrer exakten Quellen-/Zielbelege fortsetzen?"):
                return
            dialog.set_busy(True, "Vorbereitete Kopien und unveränderte Nachweise werden geprüft …", write=True)
            def work():
                if not valid():
                    raise ValueError("Ergebnisspeicher geändert. Dialog bitte neu öffnen.")
                return self._services.results.recover_monthly_archive(store_path=store, context_guard=valid)
            if not self._task_runner.submit("monthly-archive-recovery", work,
                on_success=lambda result: dialog.set_busy(False, f"{len(result)} Vorgang/Vorgänge vollständig abgeglichen.") if dialog.winfo_exists() else None,
                on_error=lambda exc: dialog.set_busy(False, str(exc)) if dialog.winfo_exists() else None):
                dialog.set_busy(False, "Eine Wiederaufnahme läuft bereits. Bitte deren Abschluss abwarten.")
        MonthlyArchiveDialog(self, on_preview=preview, on_commit=commit, on_recover=recover,
            initial_cutoff=datetime.now().date().isoformat(), initials=self._settings.operator_initials)

    def _open_report_pdf(self) -> None:
        if not self._require_services():
            return
        results = self._views["results"]
        descriptor = results.current_detail_descriptor()
        report_id, store = descriptor
        if not report_id or not store:
            self._show_info_dialog(self, "PDF", "Kein Bericht ausgewählt.")
            return
        scope = self._refresh_scope()
        if not self._ui_store_matches(store):
            self._show_info_dialog(self, "PDF", "Der Ergebnisspeicher wurde gewechselt. Bitte aktualisieren.")
            return

        def work() -> str:
            # This descriptor getter reads the immutable displayed DTO, not Tk.
            if scope != self._refresh_scope() or not self._ui_store_matches(store) or results.current_detail_descriptor() != descriptor:
                return ""
            return self._services.results.open_report_pdf(report_id, store_path=store)

        def on_success(_path: str) -> None:
            return

        def on_error(exc: BaseException) -> None:
            if scope != self._refresh_scope() or not self._ui_store_matches(store) or results.current_detail_descriptor() != descriptor:
                return
            if isinstance(exc, self._ReportNotFoundError):
                self._show_error_dialog(self, "PDF", "Bericht nicht gefunden.")
                return
            if isinstance(exc, self._PathOpenError):
                message = "Die PDF konnte nicht geöffnet werden."
                if str(exc) == "report_pdf_ambiguous":
                    message = "Der PDF-Pfad ist mehrdeutig."
                elif str(exc) == "report_pdf_missing":
                    message = "Für diesen Bericht ist kein PDF-Pfad hinterlegt."
                self._show_error_dialog(self, "PDF", message, details=str(exc))
                return
            self._show_task_error(exc)

        self._task_runner.submit(f"open-pdf-{report_id}", work, on_success=on_success, on_error=on_error)

    def _save_settings(self) -> None:
        if not self._require_services():
            return
        settings_view = self._views["settings"]
        settings = settings_view.collect_settings(device_id_map=self._device_label_map)
        edit_generation = settings_view.edit_generation
        self._settings_save_latest_id += 1
        request_id = self._settings_save_latest_id
        self._settings_save_latest = settings
        self._settings_save_latest_edit_generation = edit_generation

        if self._task_runner.is_active(self.TASK_SETTINGS_SAVE):
            settings_view.set_status_message("Speichern läuft bereits – bitte warten.")
            return

        self._start_settings_save(settings, request_id, edit_generation)

    def _maybe_start_pending_settings_save(self) -> None:
        if self._task_runner.is_active(self.TASK_SETTINGS_SAVE):
            return
        if self._settings_save_latest is None:
            return
        if self._settings_save_inflight_id == self._settings_save_latest_id:
            return
        self._start_settings_save(
            self._settings_save_latest,
            self._settings_save_latest_id,
            self._settings_save_latest_edit_generation,
        )

    def _start_settings_save(self, settings: object, request_id: int, edit_generation: int) -> None:
        settings_view = self._views["settings"]
        self._settings_save_inflight_id = request_id

        def work() -> object:
            return self._services.settings.save(settings)

        def on_success(saved: object) -> None:
            self._settings_save_inflight_id = None
            store_changed = self._accept_settings_snapshot(saved)
            if request_id < self._settings_save_latest_id:
                self._views["dashboard"].render_watch_settings(saved)
                self._reschedule_watch()
                self._maybe_start_pending_settings_save()
                if store_changed:
                    self.refresh_current_view()
                return
            settings_view.mark_saved_generation(edit_generation)
            settings_view.set_status_message("Einstellungen gespeichert.")
            if self.__dict__.get("_device_inventory") is not None:
                self._render_import_device_context(saved, self._device_inventory)
            self._views["dashboard"].render_watch_settings(saved)
            self._reschedule_watch()
            if store_changed:
                self.refresh_current_view()

        def on_error(exc: BaseException) -> None:
            from interfaces.tk.view_models import format_user_error_message

            self._settings_save_inflight_id = None
            if request_id < self._settings_save_latest_id:
                self._maybe_start_pending_settings_save()
                return
            if isinstance(exc, self._SettingsValidationError):
                settings_view.set_status_message(format_user_error_message(exc))
            elif isinstance(exc, self._SettingsSaveError):
                message, details = self._friendly_error_parts(exc)
                self._show_error_dialog(self, "Einstellungen", message, details=details)
            else:
                self._show_task_error(exc)

        submitted = self._task_runner.submit(
            self.TASK_SETTINGS_SAVE,
            work,
            on_success=on_success,
            on_error=on_error,
        )
        if not submitted:
            self._settings_save_inflight_id = None
            settings_view.set_status_message("Speichern läuft bereits – bitte warten.")

    def _pick_watch_input_folder(self) -> None:
        path = filedialog.askdirectory(parent=self, title="Eingabeordner wählen")
        if path:
            self._views["settings"].set_watch_input_path(path)

    def _pick_watch_backup_folder(self) -> None:
        path = filedialog.askdirectory(parent=self, title="Archivordner wählen")
        if path:
            self._views["settings"].set_watch_backup_path(path)

    def _pick_sqlite_path(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self,
            title="SQLite-Datei wählen",
            defaultextension=".sqlite3",
            filetypes=[("SQLite", "*.sqlite3"), ("Alle Dateien", "*.*")],
        )
        if path:
            self._views["settings"].set_sqlite_path(path)

    def _reload_devices(self) -> None:
        if not self._require_services():
            return
        if self._current_view == "settings":
            self.refresh_current_view()
            return
        settings_view = self._views["settings"]

        def work() -> object:
            inventory = self._services.settings.reload_device_inventory()
            timing = self._services.settings.get_watch_timing()
            return inventory, timing

        def on_success(result: tuple[object, object]) -> None:
            inventory, timing = result
            self._device_label_map = {
                item.choice_label: item.device_id for item in inventory.devices
            }
            settings_view.render_settings(self._settings, devices=inventory.devices, timing=timing)

        self._task_runner.submit("devices-reload", work, on_success=on_success, on_error=self._show_task_error)

    def _qc_store_is_displayed(self, store_path: str) -> bool:
        current = str(getattr(self._settings, "sqlite_path", "") or "")
        return bool(current and Path(current).resolve() == Path(store_path).resolve())

    def _qc_initials(self) -> str:
        return str(getattr(self._settings, "operator_initials", "") or "")

    def _show_qc_error(self, exc: BaseException) -> None:
        from src.application.api import QualityControlApplicationError

        if isinstance(exc, QualityControlApplicationError):
            self._show_error_dialog(self, "Qualitätskontrolle", str(exc))
        else:
            self._show_task_error(exc)

    def _submit_qc_write(self, work, dialog, store_path: str, *, results=False, store_generation=None) -> None:
        if (not self._qc_store_is_displayed(store_path) or (store_generation is not None
                and store_generation != self.__dict__.get("_store_generation", 0))):
            self._show_error_dialog(self, "Qualitätskontrolle", "Der Ergebnisspeicher wurde gewechselt. Bitte den Dialog schließen und neu laden.")
            return
        dialog.save_button.configure(state="disabled")

        def success(_result):
            if dialog.winfo_exists():
                dialog.destroy()
            if self._qc_store_is_displayed(store_path):
                self._open_qc_lots() if results else self._reload_devices()

        def error(exc):
            if dialog.winfo_exists():
                dialog.save_button.configure(state="normal")
            self._show_qc_error(exc)

        if not self._task_runner.submit("qc-write", work, on_success=success, on_error=error):
            dialog.save_button.configure(state="normal")

    def _open_qc_configuration(self, kind: str) -> None:
        from uuid import uuid4
        from interfaces.tk.widgets.dialogs import show_qc_initials_dialog, show_qc_inventory_dialog, show_qc_profile_dialog

        if not self._require_services():
            return
        settings_view = self._views["settings"]
        take_intent = getattr(settings_view, "take_qc_editor_intent", None)
        intent = take_intent(kind) if callable(take_intent) else None
        store_generation = self.__dict__.get("_store_generation", 0)
        navigation_generation = self.__dict__.get("_navigation_generation", 0)
        self._qc_configuration_generation += 1
        generation = self._qc_configuration_generation

        def work():
            state = self._services.settings.get_qc_configuration()
            assays, fields = [], {}
            if kind == "profiles":
                for item in self._services.rules.list_inventory(kind="active"):
                    key = str(getattr(item, "assay_key", "") or "")
                    if key:
                        label = str(getattr(item, "assay_name", "") or "Assayname fehlt")
                        ids = getattr(item, "manufacturer_keys", (key,))
                        for identifier in ids:
                            assays.append((label + (" · " + identifier if len(ids) > 1 else ""), identifier))
                            fields[identifier] = self._services.rules.list_fields(identifier)
            return state, assays, fields

        def loaded(payload):
            state, assays, fields = payload
            if (generation != self._qc_configuration_generation or not self._qc_store_is_displayed(state.store_path)
                    or store_generation != self.__dict__.get("_store_generation", 0)
                    or navigation_generation != self.__dict__.get("_navigation_generation", 0)):
                return
            if intent is not None:
                create, identifier, expected_store = intent
                valid_store = self._store_key(expected_store) == self._store_key(state.store_path)
                valid_target = create or (kind == "devices" and any(str(row["device_id"]) == identifier for row in state.inventory["snapshot"]["devices"]))
                valid_target = valid_target or (not create and kind == "profiles" and any(str(row["version_id"]) == identifier for row in state.profiles))
                if not valid_store or not valid_target:
                    self._show_info_dialog(self, "Einstellungen", "Die ausgewählte Zeile ist nicht mehr aktuell. Bitte den Bestand neu laden.")
                    return
            if kind == "devices":
                def submit(snapshot, initials, dialog):
                    request = uuid4().hex
                    self._submit_qc_write(lambda: self._services.settings.save_qc_inventory(state, snapshot, initials, request), dialog, state.store_path,
                        store_generation=store_generation)
                target = {"create_new": intent[0], "initial_device_id": intent[1]} if intent is not None else {}
                show_qc_inventory_dialog(self, state, initials=self._qc_initials(), on_submit=submit, **target)
            elif kind == "profiles":
                def submit(snapshot, expected, initials, dialog):
                    request = uuid4().hex
                    self._submit_qc_write(lambda: self._services.settings.save_qc_profile(state, snapshot,
                        expected_version_id=expected, operator_initials=initials, request_id=request), dialog, state.store_path,
                        store_generation=store_generation)
                target = {"initial_version_id": None if intent[0] else int(intent[1])} if intent is not None else {}
                show_qc_profile_dialog(self, state, initials=self._qc_initials(), assays=assays, field_choices=fields, on_submit=submit, **target)
            elif kind == "migrate":
                if not state.legacy_source_sha256:
                    self._show_error_dialog(self, "Geräte übernehmen", state.legacy_message)
                    return
                def submit(initials, _reason, dialog):
                    request = uuid4().hex
                    self._submit_qc_write(lambda: self._services.settings.migrate_qc_devices(state, initials, request), dialog, state.store_path,
                        store_generation=store_generation)
                show_qc_initials_dialog(self, title="Geräte übernehmen",
                    message="Vorhandene Geräte und historische Kennungen in den ausgewählten Ergebnisspeicher übernehmen. Die Originaldatei bleibt als Nachweis erhalten.",
                    initials=self._qc_initials(), on_submit=submit)

        def failed(exc):
            if (generation == self._qc_configuration_generation and store_generation == self.__dict__.get("_store_generation", 0)
                    and navigation_generation == self.__dict__.get("_navigation_generation", 0)):
                self._show_qc_error(exc)
        self._task_runner.submit(f"qc-configuration-{generation}", work, on_success=loaded, on_error=failed)

    def _open_qc_lots(self) -> None:
        if not self._require_services() or self._task_runner.is_active("qc-lots"):
            return
        self._qc_source_generation += 1
        self._qc_source_latest = None
        displayed_store = str(getattr(self._settings, "sqlite_path", "") or "")

        def loaded(cases):
            if not self._qc_store_is_displayed(displayed_store):
                return
            if cases and not self._qc_store_is_displayed(cases[0].store_path):
                return
            self._views["statistics"].render_qc_lots(cases)

        self._task_runner.submit("qc-lots", self._services.results.list_qc_lots, on_success=loaded, on_error=self._show_qc_error)

    def _load_qc_lot(self) -> None:
        view = self._views["statistics"]
        case, profile = view.selected_qc_case(), view.selected_qc_profile_version()
        if case is None or not profile:
            return
        self._qc_source_generation += 1
        self._qc_source_latest = (self._qc_source_generation, case, profile)
        view.set_qc_loading()
        if not self._task_runner.is_active("qc-sources"):
            self._start_qc_source_latest()

    def _start_qc_source_latest(self) -> None:
        if self._qc_source_latest is None:
            return
        generation, case, profile = self._qc_source_latest

        def work():
            detail = self._services.results.get_qc_lot_detail(case, profile_version_id=profile)
            return detail, self._services.results.get_qc_analysis(detail), self._services.results.list_qc_report_versions(detail.case)

        def finish(payload=None, error=None):
            if generation != self._qc_source_generation:
                if self._qc_source_latest is not None and self._qc_source_latest[0] == self._qc_source_generation:
                    self._start_qc_source_latest()
                return
            self._qc_source_latest = None
            view = self._views["statistics"]
            selected = view.selected_qc_case()
            if not self._qc_store_is_displayed(case.store_path) or selected is None or selected.lot_key != case.lot_key or view.selected_qc_profile_version() != profile:
                return
            if error:
                self._show_qc_error(error)
            elif payload is not None:
                detail, analysis, versions = payload
                view.render_qc_detail(detail)
                view.render_qc_analysis(analysis, versions)

        self._task_runner.submit("qc-sources", work, on_success=lambda payload: finish(payload), on_error=lambda exc: finish(error=exc))

    def _load_qc_report_version(self) -> None:
        view = self._views["statistics"]
        detail = view.selected_qc_detail()
        if detail is None:
            return
        version = view.selected_qc_report_version()
        self._qc_source_generation += 1
        generation = self._qc_source_generation
        self._qc_source_latest = None
        view.set_qc_analysis_loading()
        def work():
            return (self._services.results.get_qc_analysis(detail, evidence_lot_version_id=version),
                    self._services.results.list_qc_report_versions(detail.case))
        def loaded(payload):
            selected = view.selected_qc_case()
            if (generation != self._qc_source_generation or not self._qc_store_is_displayed(detail.case.store_path)
                    or selected is None or selected.lot_key != detail.case.lot_key or view.selected_qc_report_version() != version):
                return
            view.render_qc_analysis(*payload)
        def failed(exc):
            selected = view.selected_qc_case()
            if (generation == self._qc_source_generation and self._qc_store_is_displayed(detail.case.store_path)
                    and selected is not None and selected.lot_key == detail.case.lot_key):
                self._show_qc_error(exc)
        self._task_runner.submit(f"qc-report-{generation}", work, on_success=loaded, on_error=failed)

    def _close_qc_lot(self) -> None:
        from uuid import uuid4
        from interfaces.tk.widgets.dialogs import show_qc_close_dialog

        view = self._views["statistics"]
        detail, analysis = view.selected_qc_detail(), view.selected_qc_analysis()
        if detail is None or analysis is None or analysis.evidence_lot_version_id is not None or detail.case.state != "open":
            return
        generation = self._qc_source_generation
        def loaded(witnesses):
            selected = view.selected_qc_case()
            if (generation != self._qc_source_generation or not self._qc_store_is_displayed(detail.case.store_path)
                    or selected is None or selected.lot_key != detail.case.lot_key or view.selected_qc_analysis() is not analysis):
                return
            if detail.source_manifest["excluded"]:
                self._show_error_dialog(self, "Chargenabschluss", "Offene Messungen zuerst klären. Bitte Quellen prüfen.")
                return
            def submit(witness, initials, dialog):
                request = uuid4().hex
                self._submit_qc_write(lambda: self._services.results.close_qc_lot(detail, analysis, witness,
                    operator_initials=initials, request_id=request), dialog, detail.case.store_path, results=True)
            show_qc_close_dialog(self, detail, witnesses, initials=self._qc_initials(), on_submit=submit)
        self._task_runner.submit("qc-witnesses", lambda: self._services.results.list_qc_close_witnesses(detail),
            on_success=loaded, on_error=self._show_qc_error)

    def _export_qc_report(self, *, print_copy=False) -> None:
        view = self._views["statistics"]
        analysis = view.selected_qc_analysis()
        if analysis is None or analysis.evidence_lot_version_id is None:
            return
        destination = filedialog.asksaveasfilename(parent=self, title="Druckkopie speichern" if print_copy else "Gespeicherten PDF-Nachweis exportieren",
            initialfile="QC-Druckkopie.pdf" if print_copy else "QC-Auswertung.pdf", defaultextension=".pdf", filetypes=[("PDF", "*.pdf")], confirmoverwrite=False)
        if not destination:
            return
        generation = self._qc_source_generation
        include_explanations = print_copy and view._qc_include_explanations.get()
        options = dict(print_copy=True, show_manufacturer=view._qc_manufacturer.get(), show_sd=view._qc_sd.get()) if print_copy else {}
        def saved(result):
            if generation == self._qc_source_generation and self._qc_store_is_displayed(analysis.case.store_path):
                self._show_info_dialog(self, "PDF-Nachweis", "Die Druckkopie wurde gespeichert." if print_copy else "Der gespeicherte PDF-Nachweis wurde unverändert exportiert.")
        self._task_runner.submit("qc-export", lambda: self._services.results.export_qc_report(analysis.case,
            evidence_lot_version_id=analysis.evidence_lot_version_id, destination=destination, include_explanations=include_explanations, **options), on_success=saved, on_error=self._show_qc_error)

    def _configure_qc_lot(self) -> None:
        from uuid import uuid4
        from interfaces.tk.widgets.dialogs import show_qc_lot_dialog

        detail = self._views["statistics"].selected_qc_detail()
        if detail is None:
            return
        def submit(references, initials, dialog):
            request = uuid4().hex
            self._submit_qc_write(lambda: self._services.results.save_qc_lot(detail, references,
                operator_initials=initials, request_id=request), dialog, detail.case.store_path, results=True)
        show_qc_lot_dialog(self, detail, initials=self._qc_initials(), on_submit=submit)

    def _reopen_qc_lot(self) -> None:
        from uuid import uuid4
        from interfaces.tk.widgets.dialogs import show_qc_initials_dialog

        detail = self._views["statistics"].selected_qc_detail()
        if detail is None or detail.case.state != "closed":
            return
        def submit(initials, reason, dialog):
            request = uuid4().hex
            self._submit_qc_write(lambda: self._services.results.reopen_qc_lot(detail,
                operator_initials=initials, request_id=request, reason=reason), dialog, detail.case.store_path, results=True)
        show_qc_initials_dialog(self, title="Charge wieder öffnen", message="Frühere Auswertungen und PDF-Nachweise bleiben unverändert erhalten.",
            initials=self._qc_initials(), require_reason=True, on_submit=submit)

    def _open_output_folder(self) -> None:
        if not self._require_services():
            return

        def work() -> str:
            return self._services.settings.open_output_folder()

        def on_success(_path: str) -> None:
            return

        def on_error(exc: BaseException) -> None:
            message, details = self._friendly_error_parts(exc)
            self._show_error_dialog(self, "Ausgabeordner", message, details=details)

        self._task_runner.submit("open-output-folder", work, on_success=on_success, on_error=on_error)

    def _validate_rules(self) -> None:
        if not self._require_services():
            return

        def work() -> dict[str, object]:
            return self._services.rules.validate_rules_integrity()

        def on_success(report: dict[str, object]) -> None:
            self._views["rules"].render_integrity_report(report)

        self._task_runner.submit("rules-validate", work, on_success=on_success, on_error=self._show_task_error)

    def open_rule_editor(self) -> None:
        self.show_view("rules")

    def _show_diagnosis_details(self) -> None:
        if not self._require_services():
            return
        diagnostics = self._views["diagnostics"]
        job_id = diagnostics.selected_job_id()
        if not job_id:
            self._show_info_dialog(self, "Diagnose", "Bitte einen Eintrag auswählen.")
            return
        scope, generation = self._refresh_scope(), self._refresh_generation
        selection_context = diagnostics.diagnosis_selection_context()
        def is_current():
            return (self._current_view == "diagnostics" and self._refresh_scope() == scope
                    and self._refresh_generation == generation and diagnostics.selected_job_id() == job_id
                    and diagnostics.diagnosis_selection_context() == selection_context)

        def work() -> tuple[object, object]:
            item = self._services.extraction.get_job_diagnosis(job_id)
            candidates = self._services.rules.discover_assay_candidates_for_job(job_id)
            return item, candidates

        def on_success(result: tuple[object, object]) -> None:
            if not is_current():
                return
            item, candidates = result
            if item is None:
                self._show_error_dialog(self, "Diagnose", "Diagnose nicht verfügbar.")
                return
            diagnostics.render_candidates(candidates)
            details = item.technical_detail or item.friendly_message
            if item.context_text:
                details = f"{details}\n\n{item.context_text}"
            self._show_details_dialog(self, item.error_label or "Diagnose", item.friendly_message or item.file_name, details)

        self._task_runner.submit(f"diagnosis-{job_id}", work, on_success=on_success,
            on_error=lambda exc: self._show_task_error(exc) if is_current() else None)

    def _create_draft_from_candidate(self) -> None:
        if not self._require_services():
            return
        diagnostics = self._views["diagnostics"]
        candidate = diagnostics.selected_candidate()
        if candidate is None:
            self._show_info_dialog(self, "Draft", "Bitte einen Assay-Kandidaten auswählen.")
            return
        if not self._show_confirm_dialog(
            self,
            "Draft aus Kandidat",
            f"Draft für Assay '{candidate.assay_key}' anlegen?",
        ):
            return

        def work() -> object:
            return self._services.rules.create_draft_from_template_if_missing(
                candidate.assay_key,
                candidate.assay_name_hint or candidate.assay_key,
            )

        def on_success(_result: object) -> None:
            self.open_rule_editor()

        self._task_runner.submit(
            f"draft-{candidate.assay_key}",
            work,
            on_success=on_success,
            on_error=self._show_task_error,
        )

    def _retry_selected_job(self) -> None:
        if not self._require_services():
            return
        job_id = self._views["diagnostics"].selected_job_id()
        if not job_id:
            return

        def work() -> tuple[object, tuple[ProcessingOutcome, ...]]:
            diagnosis = self._services.extraction.get_job_diagnosis(job_id)
            if diagnosis is not None and getattr(diagnosis, "retry_kind", "") in {"retired", "export_only"}:
                return diagnosis, ()
            item = self._services.extraction.retry_failed(job_id)
            outcomes = self._drain_processing_queue()
            return item, outcomes

        def on_success(_result: tuple[object, tuple[ProcessingOutcome, ...]]) -> None:
            self.refresh_current_view()

        self._submit_processing(
            activity_message="Fehlerhafte Verarbeitung wird erneut ausgeführt …",
            work=work,
            on_success=on_success,
        )

    def _show_duplicate_details(self) -> None:
        if not self._require_services():
            return
        diagnostics = self._views["diagnostics"]
        descriptor = diagnostics.selected_duplicate_descriptor()
        if descriptor is None:
            return
        candidate_id, store_path, _selection_generation = descriptor
        scope, generation = self._refresh_scope(), self._refresh_generation
        def is_current():
            return self._diagnostic_duplicate_is_current(descriptor, scope, generation)

        def work() -> object:
            if not is_current():
                return None
            return self._services.results.get_duplicate_candidate_detail(candidate_id, store_path=store_path)

        def on_success(detail: object) -> None:
            if not is_current():
                return
            from interfaces.tk.view_models import format_duplicate_detail_lines
            from interfaces.tk.widgets.dialogs import show_duplicate_comparison_dialog

            if detail is None:
                self._show_error_dialog(self, "Klärfall", "Kandidat nicht gefunden.")
                return
            show_duplicate_comparison_dialog(self, detail, technical_details=format_duplicate_detail_lines(detail))

        self._task_runner.submit(
            f"duplicate-detail-{candidate_id}",
            work,
            on_success=on_success,
            on_error=lambda exc: self._show_task_error(exc) if is_current() else None,
        )

    def _discard_selected_duplicate(self) -> None:
        if not self._require_services():
            return
        diagnostics = self._views["diagnostics"]
        descriptor = diagnostics.selected_duplicate_descriptor()
        if descriptor is None:
            return
        candidate_id, store_path, _selection_generation = descriptor
        scope, generation = self._refresh_scope(), self._refresh_generation
        def is_current():
            return self._diagnostic_duplicate_is_current(descriptor, scope, generation)
        if not is_current():
            return
        if not self._show_confirm_dialog(
            self,
            "Klärfall verwerfen",
            f"Duplikat-Kandidat {candidate_id} wirklich verwerfen?",
        ):
            return
        if not is_current():
            self._show_info_dialog(self, "Klärfall verwerfen", "Die Auswahl ist nicht mehr aktuell. Bitte neu laden.")
            return

        def work() -> bool:
            if not is_current():
                return False
            self._services.results.discard_duplicate_candidate(candidate_id, store_path=store_path)
            return True

        def on_success(applied: bool) -> None:
            if applied and is_current():
                self.refresh_current_view()

        self._task_runner.submit(
            f"discard-dup-{candidate_id}",
            work,
            on_success=on_success,
            on_error=lambda exc: self._show_task_error(exc) if is_current() else None,
        )

    def _diagnostic_duplicate_is_current(self, descriptor: tuple[int, str, int], scope: tuple, generation: int) -> bool:
        return (self._current_view == "diagnostics" and self._refresh_scope() == scope and self._refresh_generation == generation
                and self._ui_store_matches(descriptor[1]) and self._views["diagnostics"].duplicate_selection_context() == descriptor)

    def _show_task_error(self, exc: BaseException) -> None:
        message, details = self._friendly_error_parts(exc)
        self._show_error_dialog(self, "Aktion", message, details=details)

    def _build_header(self, master: tk.Misc) -> None:
        header = ttk.Frame(master, style="Header.TFrame", padding=(24, 19))
        self._shell_header = header
        header.grid(row=0, column=1, sticky="ew")
        title_col = ttk.Frame(header, style="Header.TFrame")
        title_col.pack(side="left", fill="x", expand=True)
        self._header_group = ttk.Label(title_col, text="Arbeitsplatz  /", style="HeaderPath.TLabel")
        self._header_group.pack(side="left", padx=(0, 8))
        self._header_section = ttk.Label(title_col, text="Arbeitsübersicht", style="HeaderSection.TLabel")
        self._header_section.pack(side="left")
        self._header_device = ttk.Label(header, text="Gerät wird geladen …", style="HeaderDevice.TLabel", wraplength=230, justify="right")
        self._header_device.pack(side="right", padx=(12, 0))

    def _schedule_watch(self) -> None:
        if not self._require_services():
            return
        self._cancel_watch_schedule()
        self._watch_schedule_generation += 1
        generation = self._watch_schedule_generation
        task_key = f"watch-schedule-{generation}"

        def work() -> tuple[object, object, bool]:
            settings = self._services.settings.load()
            if not settings.watch_enabled:
                return settings, None, False
            timing = self._services.settings.get_watch_timing()
            return settings, timing, True

        def on_success(result: tuple[object, object, bool]) -> None:
            if generation != self._watch_schedule_generation:
                return
            _settings, timing, enabled = result
            if not enabled or timing is None:
                return
            delay_ms = max(1000, int(timing.scan_interval_s * 1000))
            self._watch_after_id = self.after(delay_ms, self._run_scheduled_watch)

        def on_error(exc: BaseException) -> None:
            if generation != self._watch_schedule_generation:
                return
            self._show_task_error(exc)

        self._task_runner.submit(task_key, work, on_success=on_success, on_error=on_error)

    def _reschedule_watch(self) -> None:
        self._schedule_watch()

    def _cancel_watch_schedule(self) -> None:
        if self._watch_after_id is not None:
            try:
                self.after_cancel(self._watch_after_id)
            except Exception:
                pass
            self._watch_after_id = None

    def _run_scheduled_watch(self) -> None:
        from interfaces.tk.view_models import build_batch_file_statuses

        self._watch_after_id = None
        if not self._require_services():
            return

        def work() -> tuple[object, tuple[ProcessingOutcome, ...]]:
            settings = self._services.settings.load()
            if not settings.watch_enabled:
                return None, ()
            summary = self._services.extraction.run_watch_cycle()
            outcomes = self._drain_processing_queue()
            return summary, outcomes

        def on_success(result: tuple[object, tuple[ProcessingOutcome, ...]]) -> None:
            summary, processing_outcomes = result
            self._refresh_changes_count()
            self._last_watch_error = ""
            if summary is not None:
                self._last_watch_summary = summary
                dashboard = self._views["dashboard"]
                dashboard.render_watch_session_summary(summary)
                if summary.outcomes:
                    statuses = build_batch_file_statuses(summary.outcomes, processing_outcomes)
                    if statuses:
                        dashboard.render_batch_statuses(statuses)
            if self._current_view != "settings":
                self.refresh_current_view()
            self._schedule_watch()

        def on_error(exc: BaseException) -> None:
            message, details = self._friendly_error_parts(exc)
            self._last_watch_summary = None
            self._last_watch_error = message
            self._views["dashboard"].render_watch_session_summary(None, error=message)
            if isinstance(exc, self._ApplicationWatchError):
                self._show_error_dialog(self, "Auto-Import", message, details=details)
            self._schedule_watch()

        if not self._submit_processing(
            activity_message="Auto-Import wird ausgeführt …",
            work=work,
            on_success=on_success,
            on_error=on_error,
        ):
            self._schedule_watch()

    def close_app(self) -> None:
        if self._task_runner.is_active(self.TASK_PROCESSING) or self._task_runner.has_in_flight_workers():
            messagebox.showinfo(
                "Bitte warten",
                "Eine Verarbeitung läuft noch. Das Fenster bleibt geöffnet, bis die Verarbeitung abgeschlossen ist.",
                parent=self,
            )
            return
        if not self._views["rules"].prepare_leave(closing=True):
            return
        self._cancel_watch_schedule()
        self._task_runner.shutdown_runner()
        self.destroy()

    def destroy(self) -> None:
        if getattr(self, "_watch_after_id", None):
            self._cancel_watch_schedule()
        if getattr(self, "_task_runner", None) and not self._task_runner.shutdown:
            self._task_runner.shutdown_runner()
        super().destroy()
