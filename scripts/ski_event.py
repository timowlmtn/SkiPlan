"""Render the local, tentative ski event."""
import datetime as dt
from pathlib import Path
from urllib.parse import quote, urlencode

ROOT = Path(__file__).resolve().parents[1]


def project_url():
    return "codex://new?" + urlencode({
        "path": str(ROOT),
        "prompt": "Read SKI-EVENT.md and OUTLOOK.md. Review the ski pick and refresh the evidence if it is stale.",
    }, quote_via=quote)


def title(pick):
    return f"Tentative ski day · {pick['name']}"


def notes(pick, checked):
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


def render_event(pick, checked, run_time):
    if not pick:
        return (
            f"# Ski event\n\nEvidence checked {checked} Eastern.\n\n"
            "**No ski event recommended.** The available data did not verify a fresh-snow day "
            "with acceptable surface conditions. See [OUTLOOK.md](OUTLOOK.md) for the reasons.\n",
            None,
        )
    day = dt.date.fromisoformat(pick["date"])
    next_day = day + dt.timedelta(days=1)
    markdown = (
        f"# {title(pick)}\n\n"
        f"**{day:%A, %B %d, %Y}** · {pick['place']} · All day\n\n"
        f"{pick['reason']} Open trails in the latest report: {pick['trails']}.\n\n"
        f"Evidence checked {checked} Eastern. Recheck the surface report before leaving.\n\n"
        f"[Resort report]({pick['report']}) · [Mountain forecast]({pick['weather']}) · "
        f"[Open SkiPlan in Codex]({project_url()})\n\n"
        "[SKI-EVENT.ics](SKI-EVENT.ics) can be imported into a calendar.\n"
    )
    fields = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//SkiPlan//Fresh Snow Outlook//EN",
        "BEGIN:VEVENT", f"UID:skiplan-{pick['weekend']}@local.skiplan",
        f"DTSTAMP:{run_time.astimezone(dt.timezone.utc):%Y%m%dT%H%M%SZ}",
        f"DTSTART;VALUE=DATE:{day:%Y%m%d}", f"DTEND;VALUE=DATE:{next_day:%Y%m%d}",
        f"SUMMARY:{escape_ics(title(pick))}", f"LOCATION:{escape_ics(pick['place'])}",
        f"DESCRIPTION:{escape_ics(notes(pick, checked))}", f"URL:{project_url()}",
        "STATUS:TENTATIVE", "TRANSP:TRANSPARENT", "END:VEVENT", "END:VCALENDAR",
    ]
    return markdown, "\r\n".join(fold_ics(line) for line in fields) + "\r\n"
