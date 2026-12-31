"""Render the calendar outlook as a Markdown table."""
from dataclasses import dataclass
import datetime as dt
import re

from drive_times import drive_duration, saved_drive_minutes
from lodging import lodging_searches
from snow_conditions import surface_label
from snow_history import describe_projection

MARKDOWN_NAME = "CALENDAR-OUTLOOK.md"
HEADINGS = ("Resort", "Description", "One-way drive", "Airbnb")
UNKNOWN_SNOW = "🎲 Feeling lucky, pal?"
EXPLORE_HEADING = "More mountains to explore"
EXPLORE_LINKS = (
    ("Mont Tremblant, Québec", "https://www.tremblant.ca/mountain-village/mountain-report"),
    ("Owl’s Head, Québec", "https://owlshead.com/en/ski-conditions/"),
    ("Mont Sutton, Québec", "https://montsutton.com/en/conditions/"),
    ("Mont-Orford, Québec", "https://montorford.com/en-ca/home"),
    ("Steamboat, Colorado", "https://www.steamboat.com/the-mountain/mountain-report"),
)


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


def describe_day(date, option, historical=None):
    if historical:
        projection, thin = historical
        if projection:
            label, _, details = describe_projection(projection).partition(" · ")
        else:
            label, details = "Forecast unavailable", "Insufficient historical coverage"
        if thin:
            historical_surface = f" · {label.split(' ', 1)[1]}" if projection else ""
            details = f"Thin start ({thin}){historical_surface} · {details}"
            label = UNKNOWN_SNOW
        if option and option["daily_weather"]:
            details += " · Live daily outlook: " + " · ".join(option["warnings"])
        return f"{label} · {date:%a %b %d} · {details}"
    if not option or not option["daily_weather"]:
        return f"Forecast unavailable · {date:%a %b %d} · No usable forecast or historical projection."
    label = surface_label(option["surface"])
    details = (" · ".join(option["warnings"]) if option["warnings"]
               else option["snow_and_temperature"].removeprefix(f"{label}. "))
    return f"{label} · {date:%a %b %d} · {details}"


def calendar_rows(resorts, origin, estimates_from, summaries, check_in, check_out, searches):
    dates = [date for week in summaries for date in week["dates"] if check_in <= date <= check_out]
    options = {(option["resort_id"], option["date"]): option for week in summaries for option in week["options"]}
    projections = {key: value for week in summaries for key, value in week.get("projections", {}).items()}
    rows = []
    for resort in resorts:
        resort_id = resort["id"]
        days = [(date, options.get((resort_id, date.isoformat())),
                 projections.get((resort_id, date.isoformat()))) for date in dates]
        if not days:
            description = ("Forecast unavailable · No ski dates in this range.",)
        else:
            description = tuple(describe_day(date, option, history) for date, option, history in days)
        drive = "Destination watch" if resort.get("watch_only") else drive_duration(
            saved_drive_minutes(resort, origin, estimates_from)
        )
        airbnb = searches[resort_id][1] if resort_id in searches else None
        rows.append(Row(resort["name"], description, drive, airbnb))
    return rows


def calendar_weekends(resorts, origin, estimates_from, summaries, saturdays, today, adults):
    columns = []
    forecasts = {week["dates"][0]: week for week in summaries}
    for saturday in saturdays:
        sunday = saturday + dt.timedelta(days=1)
        check_in = max(today, saturday - dt.timedelta(days=1))
        check_out = max(sunday, check_in + dt.timedelta(days=1))
        searches = lodging_searches(resorts, check_in, check_out, adults)
        week = forecasts.get(saturday, {"options": []})
        weekend = [week | {"dates": (saturday,)}]
        rows = calendar_rows(resorts, origin, estimates_from, weekend, saturday, saturday, searches)
        columns.append(WeekendColumn(date_range(saturday, sunday), date_range(check_in, check_out), rows))
    return columns


def add_calendar_details(picks, rows, resorts, stay, today, choice, headline):
    check_in, check_out, adults = stay
    for pick in picks:
        day = dt.date.fromisoformat(pick["date"])
        row = next(row for row in rows if row.resort == pick["name"])
        airbnb = row.airbnb
        if airbnb and not check_in <= day <= check_out:
            resort = next(resort for resort in resorts if resort["name"] == pick["name"])
            arrival = max(today, dt.date.fromisoformat(pick["weekend"]) - dt.timedelta(days=1))
            departure = max(day, arrival + dt.timedelta(days=2))
            searches = lodging_searches([resort], arrival, departure, adults)
            airbnb = searches[resort["id"]][1]
        selected = choice and choice["resort"] == pick["name"] and choice["date"] == pick["date"]
        pick["calendar"] = {
            "recommendation": headline if selected else "Tentative ski day",
            "drive": row.drive,
            "airbnb": airbnb,
        }


def resort_description(name, report):
    base = report.get("base_depth")
    if not base:
        # Older snapshots stored the base depth in the note.
        legacy_base = re.match(r"(\d+(?:\s*[–-]\s*\d+)?) in base\.", report.get("note", ""))
        if legacy_base:
            base = re.sub(r"\s*[–-]\s*", "–", legacy_base[1]) + " in"
    details = [
        name,
        f"Base: {base or 'not reported'}",
        f"Surface: {report.get('surface') or 'not reported'}",
    ]
    open_terrain = [
        f"{counts[0]}/{counts[1]} {label}" for label in ("trails", "lifts")
        if (counts := report.get(label))
    ]
    if open_terrain:
        details.append(" · ".join(open_terrain) + " open")
    if source := report.get("source"):
        date = report.get("date")
        label = f"Snow report ({date})" if date else "Snow report (undated)"
        details.append(f"[{label}]({source})")
    return "<br>".join(details)


def calendar_markdown(columns, origin, checked, adults, snow_reports, *, generated_at):
    headings = ("Resort", "One-way drive", *(column.heading for column in columns))
    guests = f"{adults} {'adult' if adults == 1 else 'adults'}"
    lines = ["# Ski calendar outlook", "", f"Outlook generated {generated_at:%Y-%m-%d %H:%M:%S %Z}",
             f"From {origin} · Evidence dated {checked} Eastern",
             f"Saturday snow outlooks · Airbnb searches for {guests}",
             "3-season projections use ECMWF IFS history when hourly forecasts are unavailable.", "",
             f"| {' | '.join(headings)} |", "| --- | --- | --- | --- | --- |"]
    resort_rows = zip(*(column.rows for column in columns))
    for rows, report in zip(resort_rows, snow_reports):
        cells = [resort_description(rows[0].resort, report), rows[0].drive]
        for row, column in zip(rows, columns):
            description = "<br>".join(row.description)
            if row.airbnb:
                description += f"<br>[Airbnb · {column.stay}]({row.airbnb})"
            cells.append(description)
        lines.append("| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |")
    lines.extend(["", f"## {EXPLORE_HEADING}", "",
                  *(f"- [{name}]({url})" for name, url in EXPLORE_LINKS),
                  "", "[Full outlook](OUTLOOK.md) · [Calendar export](SKI-EVENT.ics)", ""])
    return "\n".join(lines)
