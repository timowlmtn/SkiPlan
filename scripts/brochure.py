"""Seasonal artwork and surface illustrations for the Google Docs outlook."""

from base64 import b64encode
import datetime as dt
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from calendar_outlook import UNKNOWN_SNOW
from snow_conditions import CONDITIONS, surface_label

ASSETS = Path(__file__).resolve().parents[1] / "assets" / "brochure"
THEMES = {
    "january": ("Midwinter edition", "#102b48", "#e7f0f7"),
    "mlk": ("MLK weekend edition", "#243757", "#eef1f8"),
    "valentines": ("Valentine’s edition", "#682b49", "#faedf3"),
    "presidents": ("Presidents’ Day edition", "#243953", "#f1edf0"),
    "march": ("St. Patrick’s spring edition", "#164d40", "#e7f2ed"),
    "april": ("Pond-skimming edition", "#164e61", "#e6f4f4"),
}


def holiday_weekend(day, month):
    first = dt.date(day.year, month, 1)
    third_monday = first + dt.timedelta(days=(-first.weekday()) % 7 + 14)
    return third_monday - dt.timedelta(days=3) <= day <= third_monday


def edition(day):
    if day.month == 1 and holiday_weekend(day, 1):
        return "mlk"
    if day.month == 2:
        if day.day == 14:
            return "valentines"
        return "presidents" if holiday_weekend(day, 2) or day.day > 14 else "valentines"
    return {3: "march", 4: "april"}.get(day.month, "january")


def image_html(asset, width, height, alt=""):
    path = ASSETS / asset
    encoding = b64encode(path.read_bytes()).decode("ascii")
    subtype = "jpeg" if path.suffix == ".jpg" else "png"
    return (
        f'<img src="data:image/{subtype};base64,{encoding}" width="{width}" height="{height}" '
        f'alt={quoteattr(alt)} style="vertical-align: middle">'
    )


def cover_html(theme):
    return image_html(f"{theme}.jpg", 936, 244, f"SkiPlan {THEMES[theme][0]} cover art")


def illustrated_line(line):
    for rating in CONDITIONS:
        prefix = UNKNOWN_SNOW if rating == "unverified" else surface_label(rating)
        if line.startswith(prefix):
            label = line.split(" ", 1)[1]
            heading, separator, detail = label.partition(" · ")
            icon = image_html(f"{rating}.png", 28, 25)
            return f"{icon} <strong>{escape(heading)}</strong>{escape(separator + detail)}", label
    return escape(line), line
