from __future__ import annotations

from typing import List

from .model import QueueJob
from .queue import JobQueue, release_attempt

__all__ = [
    "QueueJob",
    "claim_next_job",
    "enqueue_pdf_job",
    "list_jobs",
    "get_job",
    "year_source_label",
    "mark_job_done",
    "mark_job_failed",
    "mark_job_pending",
    "recover_stale_jobs",
    "retry_failed_job",
    "verify_job_content_sha256",
    "release_job_attempt",
    "reconcile_completed_job",
]


def _queue(
    processing_ttl_s: float | None = None,
    claim_lock_ttl_s: float | None = None,
    max_attempts: int | None = None,
) -> JobQueue:
    kwargs: dict[str, float | int] = {}
    if processing_ttl_s is not None:
        kwargs["processing_ttl_s"] = processing_ttl_s
    if claim_lock_ttl_s is not None:
        kwargs["claim_lock_ttl_s"] = claim_lock_ttl_s
    if max_attempts is not None:
        kwargs["max_attempts"] = max_attempts
    return JobQueue(**kwargs)


def year_source_label(store, device, year_path):
    from pathlib import Path
    from hashlib import sha256
    return "year:" + sha256(repr((str(Path(store).resolve()), device, year_path)).encode()).hexdigest()


def get_job(project_root, job_id):
    return _queue().get_job(str(project_root), job_id)


def enqueue_pdf_job(
    project_root: str,
    pdf_path: str,
    source: str = "watchdog",
    *,
    expected_sha256: str | None = None,
    claim_lock_ttl_s: float | None = None,
    max_attempts: int | None = None,
) -> QueueJob:
    return _queue(claim_lock_ttl_s=claim_lock_ttl_s, max_attempts=max_attempts).enqueue_pdf_job(
        project_root, pdf_path, source, expected_sha256=expected_sha256
    )


def claim_next_job(
    project_root: str,
    worker_id: str,
    *,
    processing_ttl_s: float | None = None,
    claim_lock_ttl_s: float | None = None,
    max_attempts: int | None = None,
    job_id: str | None = None,
    retry_failed: bool = False,
    expected_sha256: str | None = None,
    expected_pdf_path: str | None = None,
    store_path: str | None = None,
    device_id: str | None = None,
    managed_attempt: bool = False,
    expected_source: str | None = None,
) -> QueueJob | None:
    return _queue(
        processing_ttl_s=processing_ttl_s,
        claim_lock_ttl_s=claim_lock_ttl_s,
        max_attempts=max_attempts,
    ).claim_next_job(project_root, worker_id, job_id=job_id, retry_failed=retry_failed,
                     expected_sha256=expected_sha256, expected_pdf_path=expected_pdf_path, store_path=store_path,
                     device_id=device_id, managed_attempt=managed_attempt, expected_source=expected_source)


def mark_job_done(
    project_root: str,
    job_id: str,
    worker_id: str = "",
    *,
    claim_lock_ttl_s: float | None = None,
    attempt_id: str | None = None,
) -> QueueJob:
    return _queue(claim_lock_ttl_s=claim_lock_ttl_s).mark_job_done(
        project_root, job_id, worker_id=worker_id, attempt_id=attempt_id
    )


def mark_job_failed(
    project_root: str,
    job_id: str,
    error: str,
    worker_id: str = "",
    *,
    claim_lock_ttl_s: float | None = None,
    attempt_id: str | None = None,
) -> QueueJob:
    return _queue(claim_lock_ttl_s=claim_lock_ttl_s).mark_job_failed(
        project_root, job_id, error, worker_id=worker_id, attempt_id=attempt_id
    )


def mark_job_pending(
    project_root: str,
    job_id: str,
    reason: str,
    worker_id: str = "",
    *,
    claim_lock_ttl_s: float | None = None,
    attempt_id: str | None = None,
) -> QueueJob:
    return _queue(claim_lock_ttl_s=claim_lock_ttl_s).mark_job_pending(
        project_root, job_id, reason, worker_id=worker_id, attempt_id=attempt_id
    )


def retry_failed_job(
    project_root: str,
    job_id: str,
    reason: str = "retry_requested",
    worker_id: str = "",
    *,
    claim_lock_ttl_s: float | None = None,
) -> QueueJob:
    return _queue(claim_lock_ttl_s=claim_lock_ttl_s).retry_failed_job(
        project_root, job_id, reason=reason, worker_id=worker_id
    )


def recover_stale_jobs(
    project_root: str,
    processing_ttl_s: float = 300.0,
    *,
    claim_lock_ttl_s: float | None = None,
) -> int:
    return _queue(
        processing_ttl_s=processing_ttl_s,
        claim_lock_ttl_s=claim_lock_ttl_s,
    ).recover_stale_jobs(project_root, processing_ttl_s)


def verify_job_content_sha256(
    project_root: str,
    job_id: str,
    *,
    claim_lock_ttl_s: float | None = None,
) -> None:
    _queue(claim_lock_ttl_s=claim_lock_ttl_s).verify_job_content_sha256(project_root, job_id)


def list_jobs(project_root: str, *, create_missing: bool = True) -> List[QueueJob]:
    """List queue records; create_missing=False performs no directory writes."""
    return JobQueue().list_jobs(project_root, create_missing=create_missing)


def release_job_attempt(attempt_id: str) -> None:
    """Release only this process/thread's exact attempt lease, not a path lock."""
    release_attempt(attempt_id)


def reconcile_completed_job(project_root, job_id, *, expected_sha256, expected_pdf_path, store_path, device_id,
                            claim_lock_ttl_s=None):
    return _queue(claim_lock_ttl_s=claim_lock_ttl_s).reconcile_completed_job(project_root, job_id,
        expected_sha256=expected_sha256, expected_pdf_path=expected_pdf_path, store_path=store_path, device_id=device_id)
