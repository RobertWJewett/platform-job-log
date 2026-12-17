from __future__ import annotations

from datetime import datetime, timezone

from platform_job_log import digest
from platform_job_log.registry import JobSpec
from platform_job_log.status import RunLogRow

NOW = datetime(2026, 12, 16, 13, 0, tzinfo=timezone.utc)


def row(**kw):
    base = dict(job_name="", job_type="", expected_at="", actual_start="",
                completion_time="", status="", notes="")
    base.update(kw)
    return RunLogRow(**base)


def _jobs(monkeypatch):
    jobs = {
        "nightly": JobSpec(name="nightly", job_type="scheduled", cron="0 3 * * *"),
        "freq": JobSpec(name="freq", job_type="frequent"),
    }
    monkeypatch.setattr(digest, "JOBS", jobs)


def test_all_clear(monkeypatch):
    _jobs(monkeypatch)
    rows = [row(job_name="nightly", expected_at="2026-12-16T03:00:00Z",
                completion_time="2026-12-16T03:05:00Z", status="success"),
            row(job_name="freq", completion_time="2026-12-16T12:55:00Z", status="success")]
    subject, body, n = digest.build_digest(rows, NOW)
    assert "All clear" in subject and n == 0


def test_failure_and_warning(monkeypatch):
    _jobs(monkeypatch)
    rows = [row(job_name="nightly", expected_at="2026-12-16T03:00:00Z",
                completion_time="2026-12-16T03:05:00Z", status="warning", notes="2 items need a look"),
            row(job_name="freq", completion_time="2026-12-16T12:55:00Z", status="success"),
            row(job_name="freq", completion_time="2026-12-16T09:00:00Z", status="failed", notes="boom")]
    subject, body, n = digest.build_digest(rows, NOW)
    assert "1 problem" in subject and "boom" in body and "2 items need a look" in body


def test_missing_run_is_a_problem(monkeypatch):
    _jobs(monkeypatch)
    rows = [row(job_name="nightly", expected_at="2026-12-16T03:00:00Z")]
    subject, body, n = digest.build_digest(rows, NOW)
    assert "OVERDUE" in body and n >= 1


def test_info_rows_listed_but_not_counted(monkeypatch):
    _jobs(monkeypatch)
    rows = [row(job_name="nightly", expected_at="2026-12-16T03:00:00Z",
                completion_time="2026-12-16T03:05:00Z", status="success"),
            row(job_name="freq", completion_time="2026-12-16T12:55:00Z", status="success"),
            row(job_name="freq", completion_time="2026-12-16T09:00:00Z", status="info", notes="3 filed")]
    subject, body, n = digest.build_digest(rows, NOW)
    assert "All clear" in subject and "FYI" in body and "3 filed" in body and n == 0
