import pytest

from app.schemas.models import Remediation
from app.security.risk import find_risks, risk_reasons

DELETE = "may delete or overwrite data"
STOP = "may stop or restart something"
ACCESS = "may block or change access"
CREDENTIALS = "may change credentials"


@pytest.mark.parametrize(
    ("step", "reason"),
    [
        # Wording taken from a real model run on the sample log.
        ("Compress or truncate stale logs (e.g. `truncate -s 0` on active files).", DELETE),
        ("Verify no credentials are stored; scrub the log entry.", DELETE),
        ("Reduce contention (kill/optimize blocking queries).", STOP),
        ("Mitigate: restart the affected worker or scale out.", STOP),
        ("Tune pool timeouts or recycle idle connections.", STOP),
        ("If suspicious, block/rate-limit the source IP.", ACCESS),
        ("If so, rotate the exposed credential.", CREDENTIALS),
        # Other common dangers.
        ("Run rm -rf /var/log/app", DELETE),
        ("DROP TABLE sessions", DELETE),
        ("Delete old files.", DELETE),
        ("SELECT pg_terminate_backend(pid)", STOP),
        ("Stop the database service.", STOP),
        ("chmod 777 the folder", ACCESS),
        ("Reset the admin password.", CREDENTIALS),
    ],
)
def test_risky_steps_are_flagged(step, reason):
    assert reason in risk_reasons(step)


@pytest.mark.parametrize(
    "step",
    [
        "Run `df -h /var/log` to check disk usage.",
        "Check `dmesg -T | grep -i oom` and oom-killer logs for the killed PID.",
        "Verify log rotation is working.",
        "List long-running queries that are blocking others.",
        "Check whether connections are being dropped.",
        "Check whether the user is locked out and review the lockout policy.",
    ],
)
def test_read_only_checks_are_not_flagged(step):
    assert risk_reasons(step) == []


def test_flags_name_the_incident_and_step():
    items = [
        Remediation(incident_id="a1", steps=["Check usage.", "Delete old files."], rationale="why")
    ]
    [flag] = find_risks(items)
    assert (flag.incident_id, flag.step, flag.reasons) == ("a1", "Delete old files.", [DELETE])
