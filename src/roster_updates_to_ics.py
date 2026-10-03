"""Create an ICS containing only new or changed events from a revised roster."""

from __future__ import annotations

import argparse
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

if __package__:
    from .roster_to_ics import (
        PROJECT_ROOT,
        find_latest_roster,
        generate_ics_from_roster_matrix,
        get_roster_period,
    )
else:
    from roster_to_ics import (
        PROJECT_ROOT,
        find_latest_roster,
        generate_ics_from_roster_matrix,
        get_roster_period,
    )


@dataclass(frozen=True)
class IcsEvent:
    """An unfolded VEVENT and its local start date."""

    lines: tuple[str, ...]
    start_date: str

    @property
    def comparison_content(self) -> tuple[str, ...]:
        return tuple(
            line
            for line in self.lines
            if property_name(line) not in {"UID", "DTSTAMP"}
        )


def unfold_ics_lines(text: str) -> list[str]:
    """Unfold RFC 5545 continuation lines."""
    unfolded: list[str] = []
    for line in text.splitlines():
        if line.startswith((" ", "\t")):
            if not unfolded:
                raise ValueError("ICS file starts with an invalid folded line.")
            unfolded[-1] += line[1:]
        else:
            unfolded.append(line)
    return unfolded


def property_name(line: str) -> str:
    name = line.split(":", 1)[0].split(";", 1)[0]
    return name.upper()


def parse_events(text: str) -> list[IcsEvent]:
    """Parse VEVENT blocks and extract their DTSTART calendar date."""
    lines = unfold_ics_lines(text)
    if "BEGIN:VCALENDAR" not in lines or "END:VCALENDAR" not in lines:
        raise ValueError("Invalid ICS calendar: missing VCALENDAR boundaries.")

    events: list[IcsEvent] = []
    current: list[str] | None = None
    for line in lines:
        if line == "BEGIN:VEVENT":
            if current is not None:
                raise ValueError("Invalid ICS calendar: nested VEVENT.")
            current = [line]
        elif line == "END:VEVENT":
            if current is None:
                raise ValueError("Invalid ICS calendar: END:VEVENT without BEGIN:VEVENT.")
            current.append(line)
            start_lines = [line for line in current if property_name(line) == "DTSTART"]
            if len(start_lines) != 1:
                raise ValueError("Each VEVENT must contain exactly one DTSTART.")
            start_value = start_lines[0].split(":", 1)[1]
            match = re.match(r"(\d{8})", start_value)
            if match is None:
                raise ValueError(f"Unsupported DTSTART value: {start_value}")
            events.append(IcsEvent(tuple(current), match.group(1)))
            current = None
        elif current is not None:
            current.append(line)

    if current is not None:
        raise ValueError("Invalid ICS calendar: unterminated VEVENT.")
    if not events:
        raise ValueError("ICS calendar contains no events.")
    return events


def index_events(events: Iterable[IcsEvent], calendar_path: Path) -> dict[str, IcsEvent]:
    """Index the single daily event per date produced by roster exports."""
    indexed: dict[str, IcsEvent] = {}
    for event in events:
        if event.start_date in indexed:
            raise ValueError(
                f"{calendar_path} contains multiple events for {event.start_date}; "
                "daily roster updates require one event per date."
            )
        indexed[event.start_date] = event
    return indexed


def update_event(event: IcsEvent, existing: IcsEvent | None) -> IcsEvent:
    """Mark an event as updated and retain the prior UID when replacing it."""
    updated_lines: list[str] = []
    for line in event.lines:
        name = property_name(line)
        if name == "SUMMARY":
            value = line.split(":", 1)[1]
            if not value.endswith(" UPD"):
                value = f"{value} UPD"
            line = f"{line.split(':', 1)[0]}:{value}"
        elif name == "UID" and existing is not None:
            existing_uid = next(
                old_line.split(":", 1)[1]
                for old_line in existing.lines
                if property_name(old_line) == "UID"
            )
            line = f"UID:{existing_uid}"
        updated_lines.append(line)
    return IcsEvent(tuple(updated_lines), event.start_date)


def create_update_calendar(
    baseline_path: Path | str,
    candidate_path: Path | str,
    output_path: Path | str,
) -> int:
    """Write only changed or newly added events; return the number written."""
    baseline_path = Path(baseline_path)
    candidate_path = Path(candidate_path)
    output_path = Path(output_path)

    if not baseline_path.is_file():
        raise FileNotFoundError(
            f"Baseline calendar not found: {baseline_path}. "
            "Generate the full monthly ICS first with roster_to_ics.py."
        )

    baseline_events = index_events(
        parse_events(baseline_path.read_text(encoding="utf-8")), baseline_path
    )
    candidate_events = index_events(
        parse_events(candidate_path.read_text(encoding="utf-8")), candidate_path
    )

    changed: list[IcsEvent] = []
    for event_date, event in candidate_events.items():
        existing = baseline_events.get(event_date)
        if existing is None or existing.comparison_content != event.comparison_content:
            changed.append(update_event(event, existing))

    if not changed:
        return 0

    output_path.parent.mkdir(parents=True, exist_ok=True)
    calendar_lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//local_agent_001//Roster ICS Updates//EN",
    ]
    for event in changed:
        calendar_lines.extend(event.lines)
    calendar_lines.append("END:VCALENDAR")
    output_path.write_text("\r\n".join(calendar_lines) + "\r\n", encoding="utf-8")
    return len(changed)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create an ICS containing only changes from a revised monthly roster."
    )
    parser.add_argument(
        "input",
        nargs="?",
        help="Input roster workbook; defaults to the latest month-stamped workbook in roster/.",
    )
    parser.add_argument(
        "--person",
        default="Sathiesh M",
        help="Person to export (defaults to Sathiesh M).",
    )
    parser.add_argument(
        "--baseline",
        help="Full monthly ICS to compare against; defaults to samples/<Name>_<Month>.ics.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    input_path = Path(args.input) if args.input else find_latest_roster(PROJECT_ROOT / "roster")
    if not input_path.is_absolute():
        input_path = Path.cwd() / input_path

    period = get_roster_period(input_path)
    if period is None:
        raise ValueError(
            f"Cannot determine the month from '{input_path.name}'. "
            "Use a filename like 'Roster-October 26_UPD.xlsx'."
        )

    baseline_path = (
        Path(args.baseline)
        if args.baseline
        else PROJECT_ROOT / "samples" / f"{args.person}_{period[2]}.ics"
    )
    if not baseline_path.is_absolute():
        baseline_path = Path.cwd() / baseline_path
    output_path = baseline_path.with_name(f"{args.person}_{period[2]}_UPD.ics")

    with tempfile.TemporaryDirectory() as temp_dir:
        candidate_path = Path(temp_dir) / "candidate.ics"
        generate_ics_from_roster_matrix(input_path, candidate_path, person_name=args.person)
        changed_count = create_update_calendar(
            baseline_path,
            candidate_path,
            output_path,
        )

    if changed_count == 0:
        print(f"No changes detected between {input_path.name} and {baseline_path.name}.")
        print("No update calendar was generated.")
        return

    print(f"Generated {changed_count} changed or new event(s): {output_path}")


if __name__ == "__main__":
    main()
