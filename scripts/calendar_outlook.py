"""Render the calendar outlook as a Markdown table."""
from dataclasses import dataclass
import datetime as dt

from drive_times import drive_duration, saved_drive_minutes
from lodging import lodging_searches
from snow_conditions import surface_label

MARKDOWN_NAME = "CALENDAR-OUTLOOK.md"
HEADINGS = ("Resort", "Description", "One-way drive", "Airbnb")
UNKNOWN_SNOW = "🎲 Feeling lucky, pal?"


@dataclass(frozen=True)
class Row:
    resort: str
    description: tuple[str, ...]
    drive: str = "—"
    airbnb: str | None = None


@dataclass(frozen=True)
class WeekendColumn:
    heading: str
    stay: str
    rows: list[Row]


def date_range(start, end):
    return f"{start:%b %d}–{end:%d}" if start.month == end.month else f"{start:%b %d}–{end:%b %d}"


def describe_day(date, option):
    if not option or not option["daily_weather"]:
        return f"{UNKNOWN_SNOW} · {date:%a %b %d} · No resort forecast for this day."
    label = UNKNOWN_SNOW if option["surface"] == "unverified" else surface_label(option["surface"])
    details = (" · ".join(option["warnings"]) if option["warnings"]
               else option["snow_and_temperature"].removeprefix(f"{label}. "))
    return f"{label} · {date:%a %b %d} · {details}"


def calendar_rows(resorts, origin, estimates_from, summaries, check_in, check_out, searches):
    dates = [date for week in summaries for date in week["dates"] if check_in <= date <= check_out]
    options = {(option["resort_id"], option["date"]): option for week in summaries for option in week["options"]}
    rows = []
    for resort in resorts:
        resort_id = resort["id"]
        days = [(date, options.get((resort_id, date.isoformat()))) for date in dates]
        if len(days) != 1 and not any(option and option["daily_weather"] for _, option in days):
            description = (f"{UNKNOWN_SNOW} · No weekend forecast in this date range.",)
        else:
            description = tuple(describe_day(date, option) for date, option in days)
        drive = drive_duration(saved_drive_minutes(resort, origin, estimates_from))
        airbnb = searches[resort_id][1] if resort_id in searches else None
        rows.append(Row(resort["name"], description, drive, airbnb))
    return rows


def calendar_weekends(resorts, origin, estimates_from, summaries, saturdays, today, adults):
    columns = []
    forecasts = {week["dates"][0]: week["options"] for week in summaries}
    for saturday in saturdays:
        sunday = saturday + dt.timedelta(days=1)
        check_in = max(today, saturday - dt.timedelta(days=1))
        check_out = max(sunday, check_in + dt.timedelta(days=1))
        searches = lodging_searches(resorts, origin, estimates_from, check_in, check_out, adults)
        weekend = [{"dates": (saturday,), "options": forecasts.get(saturday, [])}]
        rows = calendar_rows(resorts, origin, estimates_from, weekend, saturday, saturday, searches)
        columns.append(WeekendColumn(date_range(saturday, sunday), date_range(check_in, check_out), rows))
    return columns


def add_calendar_details(picks, rows, resorts, origin, estimates_from, stay, today, choice, headline):
    check_in, check_out, adults = stay
    for pick in picks:
        day = dt.date.fromisoformat(pick["date"])
        row = next(row for row in rows if row.resort == pick["name"])
        airbnb = row.airbnb
        if airbnb and not check_in <= day <= check_out:
            resort = next(resort for resort in resorts if resort["name"] == pick["name"])
            arrival = max(today, dt.date.fromisoformat(pick["weekend"]) - dt.timedelta(days=1))
            departure = max(day, arrival + dt.timedelta(days=2))
            searches = lodging_searches([resort], origin, estimates_from, arrival, departure, adults)
            airbnb = searches[resort["id"]][1]
        selected = choice and choice["resort"] == pick["name"] and choice["date"] == pick["date"]
        pick["calendar"] = {
            "recommendation": headline if selected else "Tentative ski day",
            "drive": row.drive,
            "airbnb": airbnb,
        }


def calendar_markdown(columns, origin, checked, adults, *, generated_at):
    headings = ("Resort", "One-way drive", *(column.heading for column in columns))
    guests = f"{adults} {'adult' if adults == 1 else 'adults'}"
    lines = ["# Ski calendar outlook", "", f"Outlook generated {generated_at:%Y-%m-%d %H:%M:%S %Z}",
             f"From {origin} · Evidence dated {checked} Eastern",
             f"Saturday snow forecasts · Airbnb searches for {guests}", "",
             f"| {' | '.join(headings)} |", "| --- | --- | --- | --- | --- |"]
    for rows in zip(*(column.rows for column in columns)):
        cells = [rows[0].resort, rows[0].drive]
        for row, column in zip(rows, columns):
            description = "<br>".join(row.description)
            if row.airbnb:
                description += f"<br>[Airbnb · {column.stay}]({row.airbnb})"
            cells.append(description)
        lines.append("| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |")
    lines.extend(["", "[Full outlook](OUTLOOK.md) · [Calendar export](SKI-EVENT.ics)", ""])
    return "\n".join(lines)
