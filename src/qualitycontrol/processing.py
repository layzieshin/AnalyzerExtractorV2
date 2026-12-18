"""Versioned test defaults and immutable skip receipts in the selected results store."""
from __future__ import annotations

import json
from pathlib import Path

from .model import QCConfigurationError, QCConflictError, canonical_json, utc_now
from .store import read_connection, write_connection

MODES = ("statistics", "extract", "skip")


def _exists(conn, name):
    return conn is not None and conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()


def _head(conn, test):
    if _exists(conn, "assay_processing_versions"):
        row = conn.execute("SELECT * FROM assay_processing_versions WHERE test=? ORDER BY version DESC LIMIT 1",
                           (test,)).fetchone()
        if row:
            return dict(row) | {"exceptions": json.loads(row["exceptions"])}
    # Catalog test (not the individual report ID) for Anti-ENA ProfilePlus 1 IgG.
    default = "extract" if test == "(0753)" else "statistics"
    return dict(test=test, version=0, mode=default, exceptions={}, actor="", stamp="")


def processing_policies(spec, tests):
    with read_connection(spec) as conn:
        return {key: _head(conn, key) for key in tests}


def save_processing_policy(spec, test, mode, exceptions, *, expected_version, context):
    if not test or mode not in MODES or not isinstance(exceptions, dict) or any(
            not k or v not in MODES for k, v in exceptions.items()):
        raise QCConfigurationError("Ungültige Verarbeitungseinstellung.")
    with write_connection(spec) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS assay_processing_versions (
            version INTEGER PRIMARY KEY, test TEXT NOT NULL, mode TEXT NOT NULL, exceptions TEXT NOT NULL,
            actor TEXT NOT NULL, stamp TEXT NOT NULL, request_id TEXT NOT NULL UNIQUE)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS assay_skip_receipts (
            digest TEXT PRIMARY KEY, receipt TEXT NOT NULL)""")
        head = _head(conn, test)
        if head["version"] != expected_version:
            raise QCConflictError("Verarbeitung wurde geändert. Bitte neu laden.")
        devices = conn.execute("SELECT snapshot_json FROM qc_inventory_versions ORDER BY version_id DESC LIMIT 1").fetchone()
        allowed = {d["device_id"] for d in json.loads(devices[0])["devices"]} if devices else set()
        if set(exceptions) - allowed - set(head["exceptions"]):
            raise QCConfigurationError("Unbekanntes Gerät.")
        conn.execute("""INSERT INTO assay_processing_versions(test,mode,exceptions,actor,stamp,request_id)
                     VALUES(?,?,?,?,?,?)""", (test, mode, canonical_json(exceptions), context.operator_initials,
                                                utc_now(), context.request_id))
        return _head(conn, test)


def import_decisions(spec, bindings, device):
    policies = processing_policies(spec, set(bindings.values()))
    result = {}
    for key, test in bindings.items():
        p = policies[test]
        mode = p["exceptions"].get(device, p["mode"])
        if mode not in MODES:
            raise QCConfigurationError("Unbekannter Verarbeitungsmodus.")
        if p["version"] or mode != "statistics":
            result[key] = dict(test=test, mode=mode, version=p["version"], actor=p["actor"])
    return result


def eligible_for_statistics(row):
    # This is the original import decision, never the current switch or a later revision.
    if row.get("failure_review"):
        return False
    return (row.get("source_provenance") or {}).get("processing", {}).get("mode", "statistics") == "statistics"


def skip_receipt(spec, digest):
    with read_connection(spec) as conn:
        if _exists(conn, "assay_skip_receipts"):
            row = conn.execute("SELECT receipt FROM assay_skip_receipts WHERE digest=?", (digest,)).fetchone()
            if row:
                return json.loads(row[0])
    return None


def skipped_imports(spec):
    with read_connection(spec) as conn:
        if not _exists(conn, "assay_skip_receipts"):
            return []
        return [json.loads(row[0]) for row in conn.execute(
            "SELECT receipt FROM assay_skip_receipts ORDER BY rowid DESC")]


def record_skips(spec, digest, path, device, sections):
    receipt = dict(digest=digest, path=str(Path(path).resolve()), device=device, sections=sections)
    with write_connection(spec) as conn:
        for section in sections:
            p = _head(conn, section["test"])
            if (p["version"] != section["version"] or p["exceptions"].get(device, p["mode"]) != "skip"
                    or section["actor"] != p["actor"]):
                raise QCConflictError("Verarbeitung hat sich während des Imports geändert.")
        old = conn.execute("SELECT receipt FROM assay_skip_receipts WHERE digest=?", (digest,)).fetchone()
        if old:
            saved = json.loads(old[0])
            if any(saved[k] != v for k, v in receipt.items()):
                raise QCConflictError("Abweichender Nachweis zum früheren Import.")
            return saved
        receipt["stamp"] = utc_now()
        conn.execute("INSERT INTO assay_skip_receipts VALUES(?,?)", (digest, canonical_json(receipt)))
    return receipt
