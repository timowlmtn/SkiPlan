"""Render a one-table calendar outlook and a small illustrated SVG."""
from dataclasses import dataclass
import datetime as dt
from textwrap import wrap
from xml.etree.ElementTree import Element, SubElement, indent, tostring

from drive_times import drive_duration, saved_drive_minutes
from lodging import lodging_searches
from snow_conditions import surface_label

MARKDOWN_NAME = "CALENDAR-OUTLOOK.md"
SVG_NAME = "CALENDAR-OUTLOOK.svg"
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


def calendar_markdown(columns, origin, checked, adults):
    headings = ("Resort", "One-way drive", *(column.heading for column in columns))
    guests = f"{adults} {'adult' if adults == 1 else 'adults'}"
    lines = ["# Ski calendar outlook", "", f"From {origin} · Evidence dated {checked} Eastern",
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
    lines.extend(["", f"[Illustrated preview]({SVG_NAME}) · [Full outlook](OUTLOOK.md) · [Calendar export](SKI-EVENT.ics)", ""])
    return "\n".join(lines)


def calendar_svg(columns, origin, checked, adults):
    rows_by_resort = list(zip(*(column.rows for column in columns)))
    descriptions = [
        [[line for day in row.description for line in wrap(day, 36)] for row in rows]
        for rows in rows_by_resort
    ]
    heights = [17 + 18 * max(len(lines) + bool(row.airbnb) for row, lines in zip(rows, cells))
               for rows, cells in zip(rows_by_resort, descriptions)]
    height = 174 + sum(heights)
    width = 1160
    svg = Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "viewBox": f"0 0 {width} {height}",
                          "width": str(width), "height": str(height), "role": "group",
                          "aria-labelledby": "title description"})
    SubElement(svg, "title", {"id": "title"}).text = "Ski calendar outlook"
    SubElement(svg, "desc", {"id": "description"}).text = "Snow descriptions, one-way drives and Airbnb search links."

    def rect(parent, x, y, width, height, color, radius=0):
        SubElement(parent, "rect", x=str(x), y=str(y), width=str(width), height=str(height),
                   fill=color, rx=str(radius))

    def text(parent, x, y, content, size=14, color="#172F40", weight="normal", underline=False):
        node = SubElement(parent, "text", x=str(x), y=str(y), fill=color,
                          attrib={"font-size": str(size), "font-weight": weight})
        if underline:
            node.set("text-decoration", "underline")
        node.text = content

    rect(svg, 0, 0, width, height, "#EAF3F5", 22)
    rect(svg, 16, 16, width - 32, 105, "#153748", 16)
    mountains = SubElement(svg, "g", {"aria-hidden": "true", "transform": "translate(400 0)"})
    for color, points in (("#7097A7", "565,106 617,43 665,106"), ("#56868F", "611,106 674,34 733,106"),
                          ("#F5FBFA", "600,64 617,43 634,65 622,61 615,69 609,62"),
                          ("#F5FBFA", "653,58 674,34 695,60 682,56 674,65 667,55")):
        SubElement(mountains, "polygon", points=points, fill=color)
    SubElement(mountains, "circle", cx="565", cy="53", r="7", fill="#F8CD89")
    for x, y in ((594, 38), (642, 41), (713, 49), (723, 72)):
        SubElement(mountains, "path", d=f"M{x-3} {y}h6 M{x} {y-3}v6", stroke="#E0F1F3",
                   attrib={"stroke-linecap": "round"})

    table = SubElement(svg, "g", {"font-family": "system-ui, sans-serif"})
    text(table, 36, 51, "Ski calendar outlook", 25, "#F5FBFA", "700")
    text(table, 36, 76, f"From {origin} · Evidence dated {checked} Eastern", 13, "#DDEFF2")
    guests = f"{adults} {'adult' if adults == 1 else 'adults'}"
    text(table, 36, 98, f"Saturday snow forecasts · Airbnb searches for {guests}", 13, "#DDEFF2")
    rect(table, 16, 134, width - 32, 26, "#D0E5E9", 6)
    positions = (36, 158, 272, 564, 856)
    headings = ("Resort", "One-way drive", *(column.heading for column in columns))
    for x, heading in zip(positions, headings):
        text(table, x, 152, heading, 12, "#153748", "700")

    y = 160
    for index, (rows, cells, line_height) in enumerate(zip(rows_by_resort, descriptions, heights)):
        rect(table, 16, y, width - 32, line_height, "#F4F9FA" if index % 2 else "#FFFFFF")
        for line, value in enumerate(wrap(rows[0].resort, 14)):
            text(table, positions[0], y + 22 + line * 18, value, weight="700")
        text(table, positions[1], y + 22, rows[0].drive)
        for x, row, content, column in zip(positions[2:], rows, cells, columns):
            for line, value in enumerate(content):
                text(table, x, y + 22 + line * 18, value, size=13)
            if row.airbnb:
                link = SubElement(table, "a", href=row.airbnb, target="_blank",
                                  attrib={"aria-label": f"Airbnb search for {row.resort}, {column.stay}"})
                text(link, x, y + 22 + len(content) * 18, f"Airbnb · {column.stay}",
                     12, "#095F60", "700", underline=True)
        y += line_height
    indent(svg)
    return tostring(svg, encoding="unicode") + "\n"
