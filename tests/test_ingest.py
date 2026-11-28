import pytest

from app.ingest.parser import group_incidents, parse_events
from app.security.redact import redact


@pytest.mark.parametrize(
    ("line", "private"),
    [
        ("Authorization: Bearer abcdefgh12345678", "abcdefgh12345678"),
        ("password=example-only", "example-only"),
        ('"api_key": "fake value"', "fake value"),
        ("DB_PASSWORD=example-only", "example-only"),
        ("postgres://user:example-only@db/app", "example-only"),
        ("user jane.doe@example.com", "jane.doe@example.com"),
        ("from 192.0.2.14", "192.0.2.14"),
    ],
)
def test_redact_masks_private_values(line, private):
    clean, count = redact(line)
    assert private not in clean
    assert count >= 1


def test_redact_leaves_normal_text():
    assert redact("ERROR database timeout") == ("ERROR database timeout", 0)


def test_repeats_that_differ_by_numbers_are_grouped():
    log = "INFO ok\nERROR timeout after 30 ms\nERROR timeout after 45 ms\nWARN slow"
    incidents = group_incidents(parse_events(log))
    assert [(i.level, i.count, i.line_numbers) for i in incidents] == [
        ("ERROR", 2, [2, 3]),
        ("WARNING", 1, [4]),
    ]
