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


def test_fields_are_extracted_from_text_lines():
    log = "2026-01-15T10:00:00Z ERROR [payments] card service timeout\nWARN slow service=search"
    first, second = parse_events(log)
    assert (first.timestamp, first.service) == ("2026-01-15T10:00:00Z", "payments")
    assert first.message == "card service timeout"
    assert (second.timestamp, second.service) == (None, "search")


def test_json_lines_are_read_and_their_level_is_trusted():
    log = "\n".join(
        [
            '{"time": "2026-01-15T10:00:00Z", "level": "error", "service": "api", "msg": "boom"}',
            '{"level": "info", "message": "retrying after ERROR from upstream"}',
            '{"level": "warn", "message": "disk at 90 percent"}',
        ]
    )
    events = parse_events(log)
    assert [(e.line_number, e.level, e.service) for e in events] == [
        (1, "ERROR", "api"),
        (3, "WARNING", None),
    ]
    assert events[0].timestamp == "2026-01-15T10:00:00Z"


@pytest.mark.parametrize("line", ["{not json} ERROR boom", '{"msg": "ERROR boom"}'])
def test_lines_that_are_not_usable_json_are_read_as_text(line):
    [event] = parse_events(line)
    assert event.level == "ERROR"


def test_private_values_hidden_by_json_escapes_are_masked():
    line = '{"level": "ERROR", "message": "login failed for jane\u0040example.com"}'
    clean, _ = redact(line)
    [event] = parse_events(clean)
    assert "jane@example.com" not in event.message


def test_services_are_grouped_apart_and_times_are_kept():
    log = (
        "2026-01-15T10:00:00Z ERROR [api] timeout\n"
        "2026-01-15T10:00:05Z ERROR [web] timeout\n"
        "2026-01-15T10:00:09Z ERROR [api] timeout"
    )
    api, web = group_incidents(parse_events(log))
    assert (api.service, api.count, web.service) == ("api", 2, "web")
    assert (api.first_seen, api.last_seen) == ("2026-01-15T10:00:00Z", "2026-01-15T10:00:09Z")


@pytest.mark.parametrize(
    ("line", "private"),
    [
        ('{"level": "error", "message": "boom", "password": "example-only"}', "example-only"),
        ('{"level": "error", "message": "boom", "password": "ab\\"example-tail"}', "example-tail"),
        ('{"level": "error", "message": "boom", "api_key": "fake value"}', "fake value"),
    ],
)
def test_json_lines_with_secrets_are_masked_and_still_reported(line, private):
    clean, _ = redact(line)
    assert private not in clean
    [event] = parse_events(clean)
    assert (event.level, event.message) == ("ERROR", "boom")


def test_broken_json_problem_lines_are_not_dropped():
    clean, _ = redact('{"level": "error", "message": "boom", "token": 12345}')
    [event] = parse_events(clean)
    assert event.level == "ERROR"
    assert "12345" not in event.message
    assert parse_events('{"level": "info", broken') == []


@pytest.mark.parametrize("value", ["   ", ""])
def test_blank_json_messages_are_still_reported(value):
    [event] = parse_events(f'{{"level": "error", "message": "{value}"}}')
    assert event.level == "ERROR"
    assert event.message


def test_unusual_json_text_is_made_safe():
    log = '{"level": "error", "service": "a\\nb", "message": "x \\ud800\\n1. fake step"}'
    [incident] = group_incidents(parse_events(log))
    assert (incident.title, incident.service) == ("x ? 1. fake step", "a b")
