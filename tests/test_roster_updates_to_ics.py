from pathlib import Path

from src.roster_updates_to_ics import create_update_calendar, parse_events


def calendar_text(*events: str) -> str:
    return "\r\n".join(
        ["BEGIN:VCALENDAR", "VERSION:2.0", *events, "END:VCALENDAR", ""]
    )


def event(uid: str, day: str, summary: str, description: str = "") -> str:
    lines = [
        "BEGIN:VEVENT",
        f"UID:{uid}",
        "DTSTAMP:20261003T173200Z",
        f"DTSTART;VALUE=DATE:{day}",
        f"DTEND;VALUE=DATE:{day}",
        f"SUMMARY:{summary}",
    ]
    if description:
        lines.append(f"DESCRIPTION:{description}")
    lines.append("END:VEVENT")
    return "\r\n".join(lines)


def test_update_calendar_includes_only_changed_events_and_preserves_uid(
    tmp_path: Path,
) -> None:
    baseline = tmp_path / "Sathiesh M_October.ics"
    candidate = tmp_path / "candidate.ics"
    output = tmp_path / "Sathiesh M_October_UPD.ics"
    baseline.write_text(
        calendar_text(
            event("old-01", "20261001", "S1"),
            event("old-02", "20261002", "Off"),
        ),
        encoding="utf-8",
    )
    candidate.write_text(
        calendar_text(
            event("new-01", "20261001", "S2"),
            event("new-02", "20261002", "Off"),
            event("new-03", "20261003", "S1"),
        ),
        encoding="utf-8",
    )

    count = create_update_calendar(baseline, candidate, output)

    assert count == 2
    changed_events = parse_events(output.read_text(encoding="utf-8"))
    assert len(changed_events) == 2
    assert "UID:old-01" in changed_events[0].lines
    assert "SUMMARY:S2 UPD" in changed_events[0].lines
    assert "UID:new-03" in changed_events[1].lines
    assert "SUMMARY:S1 UPD" in changed_events[1].lines
    assert all("20261002" not in line for event_item in changed_events for line in event_item.lines)


def test_update_calendar_writes_nothing_when_there_are_no_changes(
    tmp_path: Path,
) -> None:
    baseline = tmp_path / "Sathiesh M_October.ics"
    candidate = tmp_path / "candidate.ics"
    output = tmp_path / "Sathiesh M_October_UPD.ics"
    baseline.write_text(calendar_text(event("old", "20261001", "Off")), encoding="utf-8")
    candidate.write_text(calendar_text(event("new", "20261001", "Off")), encoding="utf-8")

    count = create_update_calendar(baseline, candidate, output)

    assert count == 0
    assert not output.exists()


def test_update_calendar_detects_changed_descriptions(tmp_path: Path) -> None:
    baseline = tmp_path / "baseline.ics"
    candidate = tmp_path / "candidate.ics"
    output = tmp_path / "updates.ics"
    baseline.write_text(
        calendar_text(event("old", "20261001", "Off", "Old colleagues")),
        encoding="utf-8",
    )
    candidate.write_text(
        calendar_text(event("new", "20261001", "Off", "Updated colleagues")),
        encoding="utf-8",
    )

    assert create_update_calendar(baseline, candidate, output) == 1
    updated = parse_events(output.read_text(encoding="utf-8"))[0]
    assert "SUMMARY:Off UPD" in updated.lines
    assert "DESCRIPTION:Updated colleagues" in updated.lines
