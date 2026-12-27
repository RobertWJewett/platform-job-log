"""Builds the single daily status email from the Run Log + Current Status logic.

Pure functions only (no Sheets or email I/O) so it is unit-testable. The
caller loads the Run Log rows (see scripts/update_status._load_rows), calls
build_digest(), and sends the result through whichever service holds the
Graph credentials (rc-webhook-listener's /daily-digest -> job_alert).

Status vocabulary a job writes via log_run_complete:
  success  - ran, nothing to report
  warning  - ran fine but found something Robert should look at (notes say what)
  failed   - the run itself failed
Plus the two computed conditions from status.py: OVERDUE (scheduled run never
reported / frequent job silent) and NO DATA.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from platform_job_log.registry import JOBS
from platform_job_log.status import RunLogRow, compute_status, _parse

_LOCAL_TZ = ZoneInfo("America/Chicago")
_WINDOW = timedelta(hours=24)


def load_rows() -> list[RunLogRow]:
    """Reads the Run Log tab (needs the caller's SA to be a Sheet editor)."""
    from platform_job_log import config
    from platform_job_log.sheets_client import worksheet
    raw = worksheet(config.RUN_LOG_TAB).get_all_values()
    header = raw[0]
    idx = {name: header.index(name) for name in config.RUN_LOG_HEADERS}
    rows = []
    for r in raw[1:]:
        r = r + [""] * (len(header) - len(r))
        rows.append(RunLogRow(**{name: r[i] for name, i in idx.items()}))
    return rows


def _row_time(r: RunLogRow) -> datetime | None:
    return _parse(r.completion_time) or _parse(r.actual_start) or _parse(r.expected_at)


def build_digest(rows: list[RunLogRow], now: datetime | None = None) -> tuple[str, str, int]:
    """Returns (subject, plain-text body, needs_attention_count)."""
    now = now or datetime.now(timezone.utc)
    since = now - _WINDOW

    problems: list[str] = []
    warnings: list[str] = []
    infos: list[str] = []
    ok_names: list[str] = []

    # 1. Computed health per registered job (catches jobs that never ran).
    for spec in JOBS.values():
        if spec.job_type == "event":
            continue
        st = compute_status(spec, rows, now)
        if st.flag in ("OVERDUE", "NO DATA"):
            problems.append(f"{spec.name}: {st.flag} - {st.detail}")
        elif st.flag == "FAILED":
            problems.append(f"{spec.name}: FAILED - {st.detail or 'no notes'}")
        elif st.flag == "WARNING":
            warnings.append(f"{spec.name}: {st.detail or 'no notes'}")
        else:
            ok_names.append(spec.name)

    # 2. Every failure / warning row logged in the last 24h, even when the job
    #    has since recovered (frequent jobs append a row per failure).
    seen = {p.split(":")[0] for p in problems} | {w.split(":")[0] for w in warnings}
    for r in rows:
        t = _row_time(r)
        if t is None or t < since or r.job_name not in JOBS or JOBS[r.job_name].job_type == "state":
            continue                    # a state job is told by its latest row alone, above
        status = r.status.strip().lower()
        when = t.astimezone(_LOCAL_TZ).strftime("%a %-I:%M %p")
        if status == "failed":
            problems.append(f"{r.job_name}: failed at {when} - {r.notes or 'no notes'}"
                            + ("" if r.job_name not in seen else " (earlier run)"))
        elif status == "warning":
            warnings.append(f"{r.job_name}: {r.notes or 'no notes'} ({when})")
        elif status == "info":
            infos.append(f"{r.notes or 'no notes'} ({when})")

    # De-duplicate while keeping order.
    problems = list(dict.fromkeys(problems))
    warnings = list(dict.fromkeys(warnings))

    attention = len(problems) + len(warnings)
    local = now.astimezone(_LOCAL_TZ).strftime("%a %b %-d")
    if problems:
        subject = f"[Daily Status] ⚠️ {len(problems)} problem(s), {len(warnings)} item(s) to review - {local}"
    elif warnings:
        subject = f"[Daily Status] {len(warnings)} item(s) to review - {local}"
    else:
        subject = f"[Daily Status] ✅ All clear - {local}"

    n_jobs = len([j for j in JOBS.values() if j.job_type != "event"])
    lines = [f"Daily status for {local}: {len(ok_names)} of {n_jobs} jobs healthy.", ""]
    if problems:
        lines += ["PROBLEMS"] + [f"  - {p}" for p in problems] + [""]
    if warnings:
        lines += ["TO REVIEW"] + [f"  - {w}" for w in warnings] + [""]
    if not problems and not warnings:
        lines += ["No problems and nothing to review in the last 24 hours.", ""]
    infos = list(dict.fromkeys(infos))
    if infos:
        lines += ["FYI (no action)"] + [f"  - {i}" for i in infos] + [""]
    lines += ["Healthy: " + (", ".join(sorted(ok_names)) if ok_names else "(none)"), "",
              "Live view: the System Status Google Sheet (Current Status tab)."]
    return subject, "\n".join(lines), attention
