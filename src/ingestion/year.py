"""Only enumerate and pin plain PDF files, never write to the annual source."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
import re
import stat

from .models import ARCH_ARCHIVED, ARCH_NOT_REQUIRED, SOURCE_WATCH_FOLDER
from .store import list_records
from .monthly_archive import _month_dir
from .monthly_files import PlainHandle, digest_handle, identity, plain_path
from .monthly_models import MonthlyArchiveError


def guard_year_source(project_root, root):
    """Pending immediate receipts may be replayed independently of the current watch folder."""
    year = Path(root).resolve()
    for record in list_records(project_root):
        if (record.source_kind == SOURCE_WATCH_FOLDER and record.archive_mode != "monthly"
                and record.archive_status not in {ARCH_ARCHIVED, ARCH_NOT_REQUIRED}):
            for target in (record.original_path, record.watch_backup_path, record.planned_archive_path, record.archive_target):
                if target and Path(target).resolve().is_relative_to(year):
                    raise ValueError("Für diesen Jahresordner ist noch eine Sofortablage offen. "
                                     "Bitte zuerst die alten Ablageaufträge klären.")


@dataclass(frozen=True)
class YearFile:
    path: Path
    month: int
    in_res: bool
    selected: bool
    fingerprint: tuple
    problem: str = ""


def _entry(path, month, res, closed):
    try:
        info = path.lstat()
        flags = getattr(info, "st_file_attributes", 0)
        if not stat.S_ISREG(info.st_mode) or flags & (0x400 | 0x1000 | 0x40000 | 0x400000):
            reason = "Nicht lokal verfügbar oder Verknüpfung. Synchronisierung prüfen."
        elif not info.st_size:
            reason = "Leere PDF. Bitte neu exportieren oder synchronisieren."
        else:
            reason = ""
        return YearFile(path, month, res, closed and not res and not reason, identity(info), reason)
    except OSError:
        return YearFile(path, month, res, False, (), "Zugriff auf PDF prüfen.")


def inspect_year(root, *, today=None):
    today = today or date.today()
    root = Path(root)
    if not root.is_absolute() or not re.fullmatch(r"[1-9][0-9]{3}", root.name):
        raise ValueError("Bitte einen Jahresordner auswählen, z. B. 2026.")
    root = plain_path(root)
    if not root.is_dir():
        raise ValueError("Jahresordner nicht erreichbar. Zugriff prüfen.")
    year = int(root.name)
    files, problems = [], []
    for month in range(1, 13):
        try:
            folder = _month_dir(root.parent, date(year, month, 1))
            if not folder.exists():
                continue
            closed = (year, month) < (today.year, today.month)
            entries = sorted(folder.iterdir(), key=lambda p: p.name.casefold())
            files.extend(_entry(p, month, False, closed) for p in entries if p.suffix.lower() == ".pdf")
            for child in entries:
                if child.name.lower() == "res" and plain_path(child).is_dir():
                    files.extend(_entry(p, month, True, False) for p in sorted(child.iterdir())
                                 if p.suffix.lower() == ".pdf")
        except (MonthlyArchiveError, OSError) as exc:
            problems.append(f"Monat {month:02}: {exc}")
    return files, problems


@contextmanager
def year_source(item):
    if item.problem:
        raise ValueError(item.problem)
    folder = item.path.parent.parent if item.in_res else item.path.parent
    if _month_dir(folder.parent.parent, date(int(folder.parent.name), item.month, 1)) != folder:
        raise ValueError("Monatsordner geändert. Bitte neu prüfen.")
    with PlainHandle(item.path) as source:
        if source.original_identity != item.fingerprint:
            raise ValueError("Datei seit Auswahl geändert. Bitte neu prüfen.")
        digest = digest_handle(source.file)
        source.verify(digest, expected_identity=item.fingerprint)
        yield digest
