"""Render tentative ski day and lodging planning exports."""
import datetime as dt
from pathlib import Path
from urllib.parse import quote, urlencode

from calendar_outlook import HEADINGS
from lodging import stay_label

ROOT = Path(__file__).resolve().parents[1]


def project_url():
    return "codex://new?" + urlencode({
        "path": str(ROOT),
        "prompt": "Read SKI-EVENT.md and OUTLOOK.md. Review the ski pick and refresh the evidence if it is stale.",
    }, quote_via=quote)


def title(pick):
    return f"Tentative ski day · {pick['name']}"


def notes(pick, checked):
    calendar = pick.get("calendar")
    if calendar:
        return (
            f"SkiPlan weekend {pick['weekend']}\n"
            f"Evidence dated {checked} Eastern.\n\n"
            "Resort | Recommendation | One-way drive | Airbnb\n"
            f"{pick['name']} | {calendar['recommendation']} | {calendar['drive']} | {calendar['airbnb'] or '—'}\n\n"
            f"{pick['reason']}\n"
            f"Resort report: {pick['report']}"
        )
    return (
        f"SkiPlan weekend {pick['weekend']}\n"
        f"Checked {checked} Eastern.\n"
        f"{pick['reason']}\n"
        f"Open trails in the current report: {pick['trails']}.\n"
        f"Recheck the resort's surface report before leaving.\n"
        f"{pick['report']}\n{pick['weather']}\n\n"
        f"Open SkiPlan in Codex: {project_url()}"
    )


def escape_ics(value):
    return value.replace("\\", "\\\\").replace("\r\n", "\n").replace("\r", "\n").replace(
        "\n", "\\n"
    ).replace(";", "\\;").replace(",", "\\,")


def fold_ics(line):
    segments = []
    segment = ""
    size = 0
    for char in line:
        width = len(char.encode("utf-8"))
        if size + width > 75:
            segments.append(segment)
            segment, size = " ", 1
        segment += char
        size += width
    return "\r\n".join([*segments, segment])


def render_ics(uid, start, end, run_time, summary, description, *, location=None, url=None):
    fields = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//SkiPlan//Fresh Snow Outlook//EN",
        "BEGIN:VEVENT", f"UID:{uid}@local.skiplan",
        f"DTSTAMP:{run_time.astimezone(dt.timezone.utc):%Y%m%dT%H%M%SZ}",
        f"DTSTART;VALUE=DATE:{start:%Y%m%d}", f"DTEND;VALUE=DATE:{end:%Y%m%d}",
        f"SUMMARY:{escape_ics(summary)}", f"DESCRIPTION:{escape_ics(description)}",
    ]
    if location:
        fields.append(f"LOCATION:{escape_ics(location)}")
    if url:
        fields.append(f"URL:{url}")
    fields.extend(["STATUS:TENTATIVE", "TRANSP:TRANSPARENT", "END:VEVENT", "END:VCALENDAR"])
    return "\r\n".join(fold_ics(line) for line in fields) + "\r\n"


def render_event(pick, checked, run_time):
    day = dt.date.fromisoformat(pick["date"])
    next_day = day + dt.timedelta(days=1)
    markdown = (
        f"# {title(pick)}\n\n"
        f"**{day:%A, %B %d, %Y}** · {pick['place']} · All day\n\n"
        f"{pick['reason']} Open trails in the latest report: {pick['trails']}.\n\n"
        f"Evidence checked {checked} Eastern. Recheck the surface report before leaving.\n\n"
        f"[Resort report]({pick['report']}) · [Mountain forecast]({pick['weather']}) · "
        "[Calendar outlook](CALENDAR-OUTLOOK.md)\n\n"
        "[SKI-EVENT.ics](SKI-EVENT.ics) can be imported into a calendar.\n"
    )
    return markdown, render_ics(f"skiplan-{pick['weekend']}", day, next_day, run_time, title(pick),
                                notes(pick, checked), location=pick["place"], url=project_url())


def render_stay_event(stay, checked, run_time, origin, rows, recommendation):
    check_in, check_out, _ = stay
    summary = "Tentative Airbnb stay planning"
    dates = stay_label(*stay)
    description = "\n".join([
        f"Airbnb planning from {origin} · {dates}",
        f"Evidence dated {checked} Eastern. No ski day qualified for this export.", recommendation, "",
        " | ".join(HEADINGS),
        *(f"{row.resort} | {' / '.join(row.description)} | {row.drive} | {row.airbnb or '—'}" for row in rows),
    ])
    markdown = (
        f"# {summary}\n\n"
        f"**{dates}** · From {origin}\n\n"
        f"Evidence dated {checked} Eastern. No ski day qualified for this export.\n\n"
        "[Calendar outlook](CALENDAR-OUTLOOK.md) has the snow descriptions, drive times, and Airbnb searches.\n\n"
        "Import [SKI-EVENT.ics](SKI-EVENT.ics) to add the tentative planning event.\n"
    )
    return markdown, render_ics(f"skiplan-stay-{check_in}", check_in, check_out, run_time, summary, description)
