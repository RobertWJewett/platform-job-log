"""A "state" job's latest report stands until a newer one."""
from datetime import datetime, timezone

from platform_job_log import digest
from platform_job_log.registry import JOBS, JobSpec
from platform_job_log.status import RunLogRow, compute_status

NOW = datetime(2027, 1, 20, 13, tzinfo=timezone.utc)
SPEC = JobSpec(name="s", job_type="state")


def row(day, status, notes):
    stamp = f"2027-01-{day:02d}T12:00:00Z"
    return RunLogRow("s", "state", "", stamp, stamp, status, notes)


def lines(rows, monkeypatch):
    monkeypatch.setattr(digest, "JOBS", {"s": SPEC})
    return digest.build_digest(rows, NOW)[1]


def test_an_old_problem_still_shows_and_a_newer_good_report_clears_it(monkeypatch):
    bad = [row(1, "failed", "broken | last-file=2027-01-01 | away=")]
    assert compute_status(SPEC, bad, NOW).flag == "FAILED" and compute_status(SPEC, bad, NOW).detail == "broken"
    body = lines(bad, monkeypatch)
    assert "PROBLEMS\n  - s: FAILED - broken\n" in body
    body = lines([row(19, "failed", "broken"), row(20, "success", "fine")], monkeypatch)
    assert "broken" not in body and "Healthy: s" in body


def test_warning_goes_to_review_once_and_no_report_is_no_data(monkeypatch):
    body = lines([row(19, "warning", "look"), row(20, "warning", "look")], monkeypatch)
    assert body.count("s: look") == 1 and "TO REVIEW" in body
    assert compute_status(SPEC, [], NOW).flag == "NO DATA"


def test_the_trust_jobs_are_registered():
    kinds = {n: JOBS[n].job_type for n in JOBS if n.startswith("trust-")}
    assert kinds == {"trust-ledger-tieout": "state", "trust-ledger-bank-file": "state",
                     "trust-ledger-holidays": "state", "trust-tieout-watch": "frequent"}
