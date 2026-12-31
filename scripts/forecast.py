"""Collect dated evidence and generate the SkiPlan outlook."""
import argparse
import concurrent.futures
import datetime as dt
import json
import logging
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from html.parser import HTMLParser
from textwrap import fill
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from analyze import advise, ranking_key, recommendation_text
from calendar_outlook import (
    MARKDOWN_NAME, add_calendar_details, calendar_markdown, calendar_rows, calendar_weekends,
)
from drive_times import drive_time_table
from lodging import lodging_searches, lodging_sections, lodging_stay
from publish_outlook import publish_if_configured
from ski_event import ROOT, render_event, render_stay_event
from snow_conditions import CONDITIONS, condition_mix, surface_label, surface_rating
from snow_history import SOURCE as HISTORY_SOURCE, describe_projection, load_seasons, project_day, weak_start
from travel import POWDER_SOURCES, ROAD_SOURCES, itinerary, nws_point, travel_points, travel_summary

LOG = logging.getLogger(__name__)
EASTERN = ZoneInfo("America/New_York")
CPC = "https://www.cpc.ncep.noaa.gov/products/predictions/WK34/"
WEATHER = "https://api.open-meteo.com/v1/forecast"
FIELDS = {
    "temperature_2m_max": "high", "temperature_2m_min": "low",
    "snowfall_sum": "snow", "rain_sum": "rain",
    "wind_gusts_10m_max": "gust", "weather_code": "code",
}
HOURLY = {
    "temperature_2m": "temp", "snowfall": "snow", "rain": "rain", "showers": "showers",
    "wind_gusts_10m": "gust", "weather_code": "code",
}
FRESH_MIN = 2.0
EPIC_MIN = 8.0
POWDER_TEMP = 28.0
POWDER_WIND = 15.0
MAX_GUST = 35
RAIN_CODES = {51, 53, 55, 61, 63, 65, 80, 81, 82}
SNOW_CODES = {71, 73, 75, 77, 85, 86}
ICE_CODES = {56, 57, 66, 67}
THUNDER_CODES = {95, 96, 99}
MONTH = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
INCHES = r'(\d+(?:\s*[–-]\s*\d+)?)\s*["”]'
SURFACE = (
    r"machine groomed|packed powder|powder|variable conditions|"
    r"loose granular|frozen granular|wet granular|hard ?pack|"
    r"wet snow|spring conditions|corn snow|icy"
)


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = False

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden = True

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = False

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(data.strip())


def load_config(path):
    try:
        import yaml
    except ImportError:
        try:
            result = subprocess.run(
                ["ruby", "-ryaml", "-rjson", "-e", "puts JSON.generate(YAML.safe_load(File.read(ARGV.fetch(0))))",
                 str(path)],
                capture_output=True, text=True, check=True,
            )
        except FileNotFoundError:
            raise SystemExit("Run make requirements to install PyYAML.") from None
        except subprocess.CalledProcessError as exc:
            raise SystemExit(f"Could not read {path.name}: {exc.stderr.strip()}") from None
        config = json.loads(result.stdout)
    else:
        try:
            config = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            raise SystemExit(f"Could not read {path.name}: {exc}") from None
    if not isinstance(config, dict):
        raise SystemExit(f"{path.name} must contain a starting_point and a resorts list.")
    starting_point = config.get("starting_point", "Lincoln, RI")
    if not isinstance(starting_point, str) or not starting_point.strip():
        raise SystemExit(f"{path.name}: starting_point must be a city and state.")
    estimates_from = config.get("drive_estimates_from", "")
    if not isinstance(estimates_from, str):
        raise SystemExit(f"{path.name}: drive_estimates_from must be a city and state.")
    resorts = config.get("resorts")
    required = {"id", "name", "place", "drive", "lat", "lon", "elevation_m", "report"}
    if not isinstance(resorts, list) or not resorts:
        raise SystemExit(f"{path.name} must contain a nonempty resorts list.")
    for number, resort in enumerate(resorts, start=1):
        if not isinstance(resort, dict) or not required.issubset(resort):
            raise SystemExit(f"{path.name}: resort {number} needs {', '.join(sorted(required))}.")
        if not isinstance(resort["id"], str) or not resort["id"].strip():
            raise SystemExit(f"{path.name}: resort {number} needs a nonempty string id.")
        if "drive_to" in resort and (not isinstance(resort["drive_to"], str) or not resort["drive_to"].strip()):
            raise SystemExit(f"{path.name}: drive_to for {resort['name']} must be a nonempty address.")
        if "drive_minutes" in resort and (type(resort["drive_minutes"]) is not int or resort["drive_minutes"] < 0):
            raise SystemExit(f"{path.name}: drive_minutes for {resort['name']} must be a nonnegative whole number.")
    if len({resort["id"] for resort in resorts}) != len(resorts):
        raise SystemExit(f"{path.name} contains duplicate resort IDs.")
    waypoints = config.get("waypoints", {})
    departure = config.get("departure_point", {})
    if not isinstance(waypoints, dict) or not isinstance(departure, dict):
        raise SystemExit(f"{path.name}: departure_point and waypoints must be mappings.")
    if departure.get("name") != starting_point.strip():
        departure = {"name": starting_point.strip()}
    for resort in resorts:
        route = resort.get("route", [])
        if not isinstance(route, list) or any(name not in waypoints for name in route):
            raise SystemExit(f"{path.name}: unknown waypoint in the {resort['name']} route.")
    for point in [*waypoints.values(), departure]:
        if not isinstance(point, dict) or not isinstance(point.get("name"), str):
            raise SystemExit(f"{path.name}: each travel point needs a name and coordinates.")
        if point is not departure or len(point) > 1:
            if not is_number(point.get("lat")) or not is_number(point.get("lon")):
                raise SystemExit(f"{path.name}: missing coordinates for {point['name']}.")
    return starting_point.strip(), resorts, {
        "waypoints": waypoints, "departure": departure, "drive_estimates_from": estimates_from.strip(),
    }


def now():
    return dt.datetime.now(EASTERN)


def fetch(url):
    headers = {"User-Agent": "SkiPlan/1.0 (personal ski forecast)"}
    if url.startswith("https://api.weather.gov/"):
        headers["User-Agent"] = os.environ.get("SKIPLAN_NWS_USER_AGENT", "SkiPlan/1.0 (personal ski planner)")
        headers["Accept"] = "application/geo+json"
    request = Request(url, headers=headers)
    with urlopen(request, timeout=12) as response:
        return response.read(4_000_000).decode("utf-8", errors="replace")


def page(url):
    parser = VisibleText()
    parser.feed(fetch(url))
    return re.sub(r"\s+", " ", " ".join(parser.parts))


def published(text, today):
    match = re.search(
        rf"(?:(?:last\s+)?updated|snow report)\s*:?\s*(?:\w+day,?\s+)?({MONTH})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?",
        text, re.I,
    )
    if match:
        month = dt.datetime.strptime(match[1][:3].title(), "%b").month
        year = int(match[3]) if match[3] else today.year - (month > today.month + 1)
        return dt.date(year, month, int(match[2])).isoformat()
    match = re.search(r"Last Updated:\s*(\d{1,2})\.(\d{1,2})\.(\d{4})", text, re.I)
    if match:
        return dt.date(int(match[3]), int(match[1]), int(match[2])).isoformat()
    return None


def count(text, label):
    ratio = r"(\d{1,3})\s*(?:/|of)\s*(\d{1,3})"
    patterns = (
        rf"\b{label}s?\s+Open\s*:\s*{ratio}\b",
        rf"\bOpen\s+{label}s?\s*:?\s*{ratio}\b",
        rf"\b{ratio}\s+{label}s?\s+Open\b(?!\s*:)",
        rf"\b{label}s?\s+Open\s+{ratio}\b",
        rf"\b{ratio}\s+{label}s?\b",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match and 0 <= int(match[1]) <= int(match[2]) and int(match[2]):
            return [int(match[1]), int(match[2])]
    return None


def reported_surface(text):
    # Bromley puts the values before their labels. Other reports put labels first.
    labeled_after = re.search(rf"\b({SURFACE})\s+Primary Surface\s+({SURFACE})\s+Secondary Surface\b", text, re.I)
    if labeled_after:
        return " / ".join(labeled_after.groups())
    primary = re.search(
        rf"\b(?:Primary Surface\s*:?|(?:Surfaces\s+)?Primary\s*:|Surface\s*:|Conditions\s*:)\s*({SURFACE})\b",
        text, re.I,
    )
    secondary = re.search(rf"\bSecondary(?: Surface)?\s*:?\s*({SURFACE})\b", text, re.I)
    return " / ".join(match[1] for match in (primary, secondary) if match)


def conditions(resort, today):
    problems = []
    best = {"source": resort["report"]}
    for url in (resort["report"], resort.get("fallback")):
        if not url:
            continue
        try:
            text = page(url)
            if resort["id"] == "king-pine" and "skinh.com" in url:
                match = re.search(r"King Pine\s+Snow Report\s*>?\s*Webcam.*?Last Updated:[^ ]*\s*\d{1,2}\.\d{1,2}\.\d{4}", text, re.I)
                text = match[0] if match else ""
            item = {
                "source": url, "date": published(text, today),
                "trails": count(text, r"(?:trail|run)"), "lifts": count(text, "lift"),
            }
            base = re.search(rf'{INCHES}\s+Base Depth\s+{INCHES}\s+Season Snowfall', text, re.I)
            base = base or re.search(rf'\bBase(?: Depth)?\s*:?\s*{INCHES}', text, re.I)
            base = base or re.search(rf'{INCHES}\s*Base(?: Depth)?\b', text, re.I)
            base = base or re.search(rf'\bBase\s+{INCHES}\s+·\s+Mid\b', text, re.I)
            if base:
                depth = re.sub(r"\s*[–-]\s*", "–", base[1])
                item["base_depth"] = f"{depth} in"
                item["note"] = f"{item['base_depth']} base."
            elif "onthesnow.com" in url:
                mid = re.search(rf'{INCHES}\s+mid-mountain\b', text, re.I)
                if mid:
                    item["base_depth"] = f"{mid[1]} in (mid-mountain)"
                    item["note"] = f"{mid[1]} in mid-mountain depth."
            surface = reported_surface(text)
            if surface:
                item["surface"] = surface
            if "onthesnow.com" in url and not item["trails"]:
                categories = re.findall(
                    r"\b(?:Beginner|Intermediate|Advanced|Expert)\s+(\d+) of (\d+) open",
                    text, re.I,
                )
                if len(categories) == 4:
                    item["trails"] = [sum(int(pair[i]) for pair in categories) for i in range(2)]
        except (OSError, ValueError) as exc:
            problems.append(f"{url}: {exc}")
            continue
        if item["date"] and item["trails"] and item["lifts"]:
            return item
        if any(item.get(field) for field in ("trails", "lifts", "date", "base_depth", "surface")):
            best = item
    best["note"] = (best.get("note", "") + " Incomplete or undated report.").strip()
    if problems:
        best["errors"] = problems
    return best


def weather(resort):
    url = WEATHER + "?" + urlencode({
        "latitude": resort["lat"], "longitude": resort["lon"],
        "elevation": resort["elevation_m"], "timezone": resort.get("timezone", str(EASTERN)),
        "daily": ",".join(FIELDS), "hourly": ",".join([*HOURLY, "wind_speed_10m"]),
        "forecast_days": 16, "past_days": 2, "timeformat": "unixtime",
        "temperature_unit": "fahrenheit", "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
    })
    try:
        result = json.loads(fetch(url))
        days = {}
        for index, timestamp in enumerate(result["daily"]["time"]):
            local_midnight = timestamp + result["utc_offset_seconds"]
            day = dt.datetime.fromtimestamp(local_midnight, dt.timezone.utc).date().isoformat()
            days[day] = {name: result["daily"][field][index] for field, name in FIELDS.items()}
        hourly = result["hourly"]
        wind = hourly.get("wind_speed_10m")
        hours = {
            str(timestamp): {name: hourly[field][index] for field, name in HOURLY.items()}
            | {"wind": wind[index] if wind else None}
            for index, timestamp in enumerate(hourly["time"])
        }
        return {"source": url, "days": days, "hours": hours}
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        return {"source": url, "days": {}, "error": str(exc)}


def regional():
    try:
        text = page(CPC)
        valid = re.search(r"Valid:\s*(\d{2} \w{3} \d{4})\s+to\s+(\d{2} \w{3} \d{4})", text)
        discussion = re.search(r"(Prognostic Discussion for Week 3-4.*?)(?:Forecaster:|$)", text)
        if not valid:
            raise ValueError("Could not verify the outlook dates.")
        start, end = (dt.datetime.strptime(s, "%d %b %Y").date().isoformat() for s in valid.groups())
        excerpt = discussion[1] if discussion else ""
        sentences = re.split(r"(?<=[.!?])\s+", excerpt)
        relevant = [s for s in sentences if re.search(r"New England|Northeast|Atlantic seaboard", s, re.I)]
        return {"source": CPC, "start": start, "end": end, "discussion": " ".join(relevant)}
    except (OSError, ValueError) as exc:
        return {"source": CPC, "error": str(exc)}


def collect(resorts, today, travel_config):
    points = {p["name"]: p for resort in resorts if not resort.get("watch_only")
              for p in travel_points(travel_config, resort) if "lat" in p}
    LOG.info("❄️ Fetching resort snow reports and Open-Meteo forecasts for %d resorts", len(resorts))
    LOG.info("🚗 Fetching NWS hourly forecasts and active alerts for %d waypoints and resorts", len(points))
    LOG.info("🗺️ Fetching the NOAA CPC week 3–4 outlook")
    with concurrent.futures.ThreadPoolExecutor(max_workers=20) as pool:
        outlook = pool.submit(regional)
        snow = [pool.submit(conditions, resort, today) for resort in resorts]
        forecasts = [pool.submit(weather, resort) for resort in resorts]
        nws = {name: pool.submit(nws_point, point, fetch) for name, point in points.items()}
        return {
            "as_of": today.isoformat(), "regional": outlook.result(),
            "nws": {name: result.result() for name, result in nws.items()},
            "resorts": {
                resort["id"]: {"conditions": snow[i].result(), "weather": forecasts[i].result()}
                for i, resort in enumerate(resorts)
            },
        }


def weekends(today):
    saturday = today + dt.timedelta(days=(5 - today.weekday()) % 7)
    if today.weekday() == 6:
        saturday = today - dt.timedelta(days=1)
    return [saturday + dt.timedelta(weeks=n) for n in range(4)]


def is_number(value):
    return isinstance(value, (float, int)) and math.isfinite(value)


def risk_from_daily(day, recent):
    warnings = []
    high = day.get("high")
    if is_number(high) and high > 32:
        warnings.append("Above freezing; slush possible")
    if (day.get("rain") or 0) > 0 or day.get("code") in RAIN_CODES:
        warnings.append("Rain forecast")
    if day.get("code") in ICE_CODES:
        warnings.append("Freezing precipitation; ice risk")
    prior_wet = any((row.get("rain") or 0) > 0 or row.get("code") in RAIN_CODES for row in recent)
    prior_thaw = any((row.get("high") or 0) >= 35 for row in recent)
    if (prior_wet or prior_thaw) and is_number(day.get("low")) and day["low"] <= 32:
        warnings.append("Recent wet or warm weather followed by freezing; ice possible")
    return warnings


def has_rain(hour):
    # The model's convective showers field can be positive during snow showers.
    return (
        hour["rain"] > 0 or hour["code"] in RAIN_CODES
        or (hour["showers"] > 0 and hour["snow"] == 0 and hour["code"] not in SNOW_CODES)
    )


def assess(date, forecast, current, lag, timezone=EASTERN):
    daily = forecast["days"]
    day = daily.get(date.isoformat())
    if not day:
        return None, ["Forecast unavailable"], None, None
    previous = [daily.get((date - dt.timedelta(days=i)).isoformat(), {}) for i in (1, 2)]
    start = int(dt.datetime.combine(date, dt.time(9), tzinfo=timezone).timestamp())
    values = forecast.get("hours", {})
    # Precipitation timestamps mark the end of the preceding hour.
    history = [values.get(str(t), {}) for t in range(start - 47 * 3600, start + 1, 3600)]
    skiing = [values.get(str(t), {}) for t in range(start, start + 7 * 3600, 3600)]
    report_window = history + skiing[1:]
    if not all(is_number(row.get(metric)) for row in report_window for metric in HOURLY.values()):
        warnings = risk_from_daily(day, previous)
        if all(is_number(row.get("snow")) for row in [day, *previous]):
            if day["snow"] + sum(row["snow"] for row in previous) < FRESH_MIN:
                warnings.append(f"Less than {FRESH_MIN:g} in even including snow after opening")
        warnings.append("Hourly snow and surface risk unverified")
        return None, warnings, None, None

    snow = sum(row["snow"] for row in history)
    high = max(row["temp"] for row in skiing)
    gust = max(row["gust"] for row in skiing[1:])
    warnings = []
    wet_surfaces = set()
    refreeze_causes = set()
    for row in report_window:
        if row["temp"] <= 32:
            refreeze_causes.update(wet_surfaces)
        if row["temp"] >= 35:
            wet_surfaces.add("thaw")
        if has_rain(row):
            wet_surfaces.add("rain")
    if refreeze_causes:
        cause = " or ".join(sorted(refreeze_causes)).capitalize()
        warnings.append(f"{cause} followed by freezing; ice risk")
    freezing_precip = any(row["code"] in ICE_CODES for row in report_window)
    rain = any(has_rain(row) for row in skiing[1:])
    slush, cold = high > 32, high < 10
    fresh, gusty = snow >= FRESH_MIN, gust >= MAX_GUST
    thunder = any(row["code"] in THUNDER_CODES for row in skiing[1:])
    if freezing_precip:
        warnings.append("Freezing precipitation; ice risk")
    if rain:
        warnings.append("Rain during ski hours")
    if slush:
        warnings.append(f"{high:g}°F during ski hours; slush possible")
    if not fresh:
        warnings.append(f"Only {snow:g} in fresh snow by 9 am")
    if gusty or thunder:
        warnings.append("Strong gusts or thunderstorms during ski hours")
    if cold:
        warnings.append("Ski-hour high below 10°F")
    powder_blocked = bool(warnings)
    if lag > 7:
        warnings.append("Extended forecast; recheck within seven days")
    trails, lifts = current.get("trails"), current.get("lifts")
    terrain_verified = (
        current.get("age") is not None and 0 <= current["age"] <= 2
        and trails and trails[1] and trails[0] / trails[1] >= 0.25 and lifts and lifts[0] > 0
    )
    if not terrain_verified:
        warnings.append("Insufficient or unverified open terrain")
    snowfall_hours = [row for row in history if row["snow"] > 0]
    temp_at_snowfall = sum(row["temp"] * row["snow"] for row in snowfall_hours) / snow if snow else None
    wind_at_snowfall = (
        sum(row["wind"] * row["snow"] for row in snowfall_hours) / snow
        if snowfall_hours and all(is_number(row.get("wind")) for row in snowfall_hours) else None
    )
    dry_powder = (temp_at_snowfall is not None and temp_at_snowfall <= POWDER_TEMP
                  and wind_at_snowfall is not None and wind_at_snowfall <= POWDER_WIND)
    epic = snow >= EPIC_MIN and dry_powder and not powder_blocked
    rating = surface_rating(freezing_precip=freezing_precip, thunder=thunder, refreeze=bool(refreeze_causes), snow=snow,
                            fresh=fresh, slush=slush, rain=rain, gusty=gusty, cold=cold, dry_powder=dry_powder,
                            epic=epic)
    quality = {"snow_by_open_in": snow, "epic": epic, "cold_light_wind": dry_powder,
               "weather_blocked": powder_blocked, "surface": rating,
               "temp_during_snow_f": temp_at_snowfall, "wind_during_snow_mph": wind_at_snowfall,
               "ski_high_f": high}
    reason = (
        f"{surface_label(rating)}. "
        f"{snow:g} in of model-estimated fresh snow in the 48 hours ending at 9 am, "
        f"with a ski-hour high of {high:g}°F and gusts up to {gust:g} mph."
    )
    if snow >= EPIC_MIN and not dry_powder:
        reason += " Powder quality is unverified or the new snow may be wet or wind-affected."
    score = (epic, dry_powder, snow, trails[0] / trails[1], -gust) if not warnings else None
    return score, warnings, reason, quality


def cell(day):
    if not day:
        return "—"
    keys = (("high", "°"), ("low", "°"), ("snow", '" snow'), ("rain", '" rain'), ("gust", " mph gust"))
    values = [f"{day[key]:g}{suffix}" if day.get(key) is not None else "—" for key, suffix in keys]
    return f"{values[0]}/{values[1]} · " + " · ".join(values[2:])



def terminal_weather(day):
    if not day:
        return "❔ Forecast unavailable"
    high, low = (f"{day[key]:g}°F" if is_number(day.get(key)) else "—" for key in ("high", "low"))
    values = [f"🌡️ {high} / {low}"]
    for key, label, unit in (("snow", "❄️ snow", " in"), ("rain", "🌧️ rain", " in"),
                             ("gust", "💨 gusts", " mph")):
        if is_number(day.get(key)):
            values.append(f"{label} {day[key]:g}{unit}")
    return "  ·  ".join(values)


def terminal_warning(warning):
    words = warning.lower()
    for term, icon in (("ice", "🧊"), ("slush", "🌡️"), ("rain", "🌧️"),
                       ("gust", "💨"), ("fresh snow", "❄️")):
        if re.search(rf"\b{term}\b", words):
            return f"{icon} {warning}"
    return f"⚠️ {warning}"


def render(resorts, evidence, run_time, starting_point, travel_config, history=None):
    today = dt.date.fromisoformat(evidence["as_of"])
    outlook = evidence["regional"]
    terminal = [
        "🎿 SkiPlan · Four-week outlook",
        f"🕒 Evidence checked {today:%B %d, %Y} Eastern",
    ]
    if evidence.get("refresh_error"):
        terminal.append(f"⚠️ {evidence['refresh_error']}")
    lines = [
        "# SkiPlan four-week outlook", "",
        f"Checked **{today:%B %d, %Y}** Eastern time. Starting point is {starting_point}.", "",
        *([evidence["brief"], ""] if evidence.get("brief") else []),
        *([evidence["refresh_error"], ""] if evidence.get("refresh_error") else []),
        f"[Travel recommendation](AI-NOTES.md) · [Calendar outlook]({MARKDOWN_NAME})", "",
        "## Current snow and terrain", "",
        "| Ski area | Trip | Trails | Lifts | Report date | Notes |",
        "|---|---|---|---|---|---|",
    ]
    for resort in resorts:
        c = evidence["resorts"][resort["id"]]["conditions"]
        counts = ["/".join(map(str, c[k])) if c.get(k) else "—" for k in ("trails", "lifts")]
        note = c.get("note", "")
        lines.append(f"| [{resort['name']}]({c['source']}) | {resort['drive']} | {' | '.join(counts)} | {c.get('date') or '—'} | {note} |")
    lines += ["", "## Weekend shortlist", "", "| Weekend | Best candidate | Forecast coverage |",
              "|---|---|---|"]
    details = []
    eligible = []
    summaries = []
    for saturday in weekends(today):
        sunday = saturday + dt.timedelta(days=1)
        label = f"{saturday:%b %d}–{sunday:%d}" if saturday.month == sunday.month else f"{saturday:%b %d}–{sunday:%b %d}"
        candidates = []
        has_daily = False
        has_near = False
        regional_days = []
        terminal_details = []
        options = []
        projections = {}
        for date in (saturday, sunday):
            if outlook.get("start", "9999") <= date.isoformat() <= outlook.get("end", "") and date >= today:
                regional_days.append(date.strftime("%a"))
        details += ["", f"### {label}", "", f"| Ski area | Sat {saturday:%b %d} | Sun {sunday:%b %d} |",
                    "|---|---|---|"]
        for resort in resorts:
            entry = evidence["resorts"][resort["id"]]
            watch_only = resort.get("watch_only", False)
            timezone = ZoneInfo(resort["timezone"]) if "timezone" in resort else EASTERN
            local_run_time = run_time.astimezone(timezone) if run_time else None
            current = entry["conditions"].copy()
            if current.get("date"):
                current["age"] = (today - dt.date.fromisoformat(current["date"])).days
            forecast = entry["weather"]
            columns = []
            terminal_details.append(f"  ⛰️  {resort['name']}")
            for date in (saturday, sunday):
                lag = (date - today).days
                day = forecast["days"].get(date.isoformat()) if lag >= 0 else None
                has_daily |= bool(day)
                has_near |= bool(day and lag <= 7)
                score, warnings, reason, quality = assess(date, forecast, current, lag, timezone) if day else (None, [], None, None)
                trip = itinerary(travel_config, resort, date, evidence.get("nws", {}), run_time) if not watch_only and 0 <= lag <= 7 else None
                if local_run_time and date == local_run_time.date() and local_run_time.hour >= 9:
                    score = None
                    if day:
                        warnings.append("Today's ski window has already started")
                rating = quality["surface"] if quality else "unverified"
                rating_label = surface_label(rating)
                status = " · ".join([rating_label, *warnings])
                history_note = ""
                if quality is None and history and date >= (run_time.date() if run_time else today):
                    projection = project_day(history.get(resort["id"], {}), date, timezone, assess)
                    thin = weak_start(current, run_time.date() if run_time else today, date)
                    if projection or thin:
                        projections[resort["id"], date.isoformat()] = (projection, thin)
                        history_note = describe_projection(projection) if projection else "Insufficient historical coverage"
                        if thin:
                            history_note = f"Thin start ({thin}) · {history_note}"
                column = f"{cell(day)}<br>**{status}**" if day else "—"
                columns.append(f"{column}<br>{history_note}" if history_note else column)
                weather_line = "Date passed" if lag < 0 else terminal_weather(day)
                terminal_details.append(f"     {date:%a}  {weather_line}")
                if day:
                    day_status = "  ·  ".join([rating_label, *map(terminal_warning, warnings)])
                    terminal_details.append(fill(day_status, width=100,
                                                 initial_indent=" " * 10, subsequent_indent=" " * 10))
                    LOG.debug("⛰️ %s %s · %s · %s", resort["name"], date, weather_line, day_status)
                if history_note:
                    terminal_details.append(fill(history_note, width=100,
                                                 initial_indent=" " * 10, subsequent_indent=" " * 10))
                if day or trip:
                    options.append({
                        "resort_id": resort["id"], "resort": resort["name"], "date": date.isoformat(),
                        "daily_weather": day, "warnings": warnings, "snow_and_temperature": reason,
                        "powder": quality, "surface": rating, "travel": trip, "score": score,
                        "watch_only": watch_only,
                    })
                if score is not None and not watch_only:
                    candidates.append({
                        "date": date.isoformat(), "weekend": saturday.isoformat(), "name": resort["name"],
                        "place": resort["place"], "score": score, "reason": reason, "forecast": cell(day),
                        "trails": "/".join(map(str, current["trails"])), "report": current["source"],
                        "travel": trip, "powder": quality,
                        "weather": entry["weather"]["source"],
                    })
            details.append(f"| [{resort['name']}]({entry['weather']['source']}) | {' | '.join(columns)} |")
        coverage = "Near-term daily" if has_near else "Extended daily" if has_daily else "Daily unavailable"
        if any(projection for projection, _ in projections.values()):
            coverage = f"{coverage} + 3-season projection" if has_daily else "3-season projection"
        if regional_days:
            coverage += f" + CPC ({', '.join(regional_days)})"
        assessed = sum(option["daily_weather"] is not None for option in options)
        LOG.info("📅 %s · %s · %d of %d forecast resort-days qualify", label, coverage, len(candidates), assessed)
        mix = condition_mix(options)
        if mix:
            LOG.info("🎿 %s surfaces · %s", label, mix)
        for option in options:
            powder = option["powder"]
            if powder and powder["epic"]:
                LOG.info("%s at %s on %s · %g in of fresh snow by 9 am", surface_label("epic"),
                         option["resort"], option["date"], powder["snow_by_open_in"])
        if candidates:
            candidates.sort(key=lambda p: ranking_key(p["score"], p["date"], p["name"]))
            best = candidates[0]
            eligible.append(best)
            label_day = dt.date.fromisoformat(best["date"]).strftime("%A")
            recommendation = f"{best['name']}, {label_day}. {best['reason']}"
            LOG.info("🎿 Best ski candidate: %s", recommendation)
        else:
            recommendation = "Skip or recheck; fresh snow and surface conditions need to qualify"
            historical_watch = [
                (resort["name"], day, projection)
                for resort in resorts for day in (saturday, sunday)
                if (entry := projections.get((resort["id"], day.isoformat())))
                and (projection := entry[0]) and not entry[1] and projection["favorable_days"]
            ]
            if historical_watch and not has_near:
                name, day, projection = max(historical_watch, key=lambda watch: (
                    watch[2]["favorable_days"] / watch[2]["sample_days"], watch[2]["snow_in"],
                ))
                recommendation = f"Historical watch: {name}, {day:%A}. {describe_projection(projection)}"
        lines.append(f"| {label} | {recommendation} | {coverage} |")
        summaries.append({"weekend": label, "dates": (saturday, sunday), "coverage": coverage,
                          "options": options, "condition_mix": mix, "projections": projections})
        icon = "✅" if candidates else "🔎"
        terminal.extend(["", f"📅 {label} · {coverage}", f"  {icon} {recommendation}"])
        if has_daily or projections:
            terminal.extend(terminal_details)
    lines += ["", "Daily cells show high/low °F, inches of snow and rain, and maximum gust in mph. **—** means unavailable. Days 8–16 carry lower confidence.", *details,
              "", "## Regional outlook", ""]
    if outlook.get("start"):
        lines.append(f"[NOAA CPC outlook]({outlook['source']}) valid {outlook['start']} through {outlook['end']}.")
        if outlook.get("summary"):
            lines.extend(["", outlook["summary"]])
    else:
        lines.append(f"[NOAA CPC outlook]({CPC}) could not be retrieved or dated during this run.")
    lines += ["", "Regional temperature and precipitation odds apply to the dates shown. Later dates stay on the watchlist until coverage reaches them.",
              "", "## Three-season projections", "",
              f"[Open-Meteo ECMWF IFS archive]({HISTORY_SOURCE}) supplies modeled weather for the same time of year "
              "at each resort. Projections use three earlier seasons and up to 15 matched days per season. "
              "Grouped days can share a storm. The sample counts describe the historical record. "
              "Projections are planning guidance. Ski-day picks and booking decisions require live evidence.",
              "", "## How to read the pick", "",
              "A pick needs at least 2 inches of fresh snow by 9 am and a ski window of 9 am–3 pm at or below freezing. Rain while skiing, freezing precipitation, or rain or thaw followed by a freeze blocks the pick. Ski-day forecasts use approximate mountain elevations. Check the resort surface report for actual conditions.", ""]
    if outlook.get("start"):
        terminal.extend(["", f"🗺️  NOAA regional outlook · {outlook['start']} to {outlook['end']}"])
        if outlook.get("summary"):
            terminal.append(outlook["summary"])
    lines += ["## Driving destinations", "",
              *drive_time_table(resorts, starting_point, travel_config["drive_estimates_from"], markdown=True), "",
              "## NWS travel and mountain outlook", ""]
    context = evidence.get("nws_context")
    if context and context["as_of"] == run_time.date().isoformat():
        lines.extend([f"[{context['name']}]({context['source']}) · {context['as_of']}. {context['summary']}", ""])
    if not any(point.get("periods") for point in evidence.get("nws", {}).values()):
        lines.extend(["Live NWS point forecasts were unavailable. The sampled travel windows are unverified.", ""])
    else:
        for week in summaries:
            for option in week["options"]:
                plan = option["travel"]
                if not plan or not any(plan["nws_sources"].values()):
                    continue
                lines.append(f"### {option['resort']} · {option['date']}")
                lines.extend(travel_summary(plan))
                for leg in [*plan["drive"].values(), plan["mountain"]]:
                    for alert in leg.get("alerts", []):
                        instruction = " ".join((alert.get("instruction") or "").split())
                        line = f"- [{alert['event']}]({alert['source']}) for {leg['window']}."
                        lines.append(line + (f" {instruction}" if instruction else ""))
                lines.append("")
        lines.extend(["Point forecasts use the future dates shown and expire as forecasts change.", ""])
    lines += ["## Forecast surface scale", "",
              "These labels describe forecast conditions. Check the resort report for observed surfaces and grooming.", "",
              "| Rating | Forecast signal |", "| --- | --- |",
              *(f"| {icon} {label} | {meaning} |" for icon, label, meaning in CONDITIONS.values()), "",
              "[POWDER snow-report guide](https://www.powder.com/how-to/how-to-read-a-snow-report) · "
              "[SKI’s ode to bad snow](https://www.skimag.com/adventure/ode/skiing-bad-snow-conditions/) · "
              "[SKI’s guide to spring corn](https://www.skimag.com/performance/instruction/spring-skiing-tips)", "",
              "## Snow quality and travel sources", "",
              f"Epic blower potential uses at least {EPIC_MIN:g} inches by 9 am, with snowfall averaging "
              f"{POWDER_TEMP:g}°F or colder and sustained winds of {POWDER_WIND:g} mph or less during snowfall.", "",
              *[f"- [{name}]({url})" for name, url in POWDER_SOURCES.items()], "",
              "NWS travel checks sample points along the planned corridor. Check closures and road conditions in the official maps before leaving.", "",
              *[f"- [{name}]({url})" for name, url in ROAD_SOURCES.items()], ""]
    return "\n".join(lines), eligible, "\n".join(terminal), summaries


def write(path, content):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, prefix=f".{path.name}.",
                                     encoding="utf-8", delete=False) as stream:
        stream.write(content)
    os.replace(stream.name, path)


def log_coverage(resorts, evidence):
    weather_count = report_count = 0
    for resort in resorts:
        current = evidence["resorts"][resort["id"]]
        snow, forecast = current["conditions"], current["weather"]
        weather_count += bool(forecast["days"])
        report_count += bool(snow.get("date") and snow.get("trails") and snow.get("lifts"))
        LOG.debug("⛷️ %s · snow report date %s, trails %s, lifts %s, %d daily and %d hourly forecasts",
                  resort["name"], snow.get("date") or "unavailable", snow.get("trails") or "unknown",
                  snow.get("lifts") or "unknown", len(forecast["days"]), len(forecast.get("hours", {})))
        if not forecast["days"]:
            LOG.warning("⚠️ Open-Meteo forecast unavailable for %s", resort["name"])
    LOG.info("❄️ Resort coverage · daily forecasts for %d/%d resorts, dated trail and lift counts for %d/%d",
             weather_count, len(resorts), report_count, len(resorts))
    points = evidence.get("nws", {})
    LOG.info("🚗 NWS coverage · hourly forecasts at %d/%d points, active alerts checked at %d/%d points. "
             "Winter alerts at %d points",
             sum(bool(point.get("periods")) for point in points.values()), len(points),
             sum("alerts" in point for point in points.values()), len(points),
             sum(bool(point.get("alerts")) for point in points.values()))
    for name, point in points.items():
        LOG.debug("📍 NWS %s · %d hourly periods, %s winter alerts", name, len(point.get("periods", [])),
                  len(point["alerts"]) if "alerts" in point else "unknown")
    regional_outlook = evidence["regional"]
    if "start" in regional_outlook:
        LOG.info("🗺️ NOAA CPC outlook covers %s through %s", regional_outlook["start"], regional_outlook["end"])
    else:
        LOG.warning("⚠️ NOAA CPC outlook dates unavailable")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", type=Path, help="Render a vetted local evidence snapshot.")
    parser.add_argument("--output", type=Path, default=ROOT)
    parser.add_argument("--details", action="store_true", help="Also print resort-by-resort weather.")
    parser.add_argument("--verbose", action="store_true", help="Log source coverage and resort-day weather and warnings.")
    parser.add_argument("--open-airbnb", action="store_true", help="Open the prepared Airbnb searches in your browser.")
    parser.add_argument("--airbnb-check-in", type=dt.date.fromisoformat, metavar="YYYY-MM-DD")
    parser.add_argument("--airbnb-check-out", type=dt.date.fromisoformat, metavar="YYYY-MM-DD")
    parser.add_argument("--airbnb-adults", type=int, default=2, help="Number of adults for lodging searches (default: 2).")
    args = parser.parse_args()
    timer = time.monotonic()
    run_time = now()
    data_dir = args.output / ".build"
    data_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S%z",
        handlers=[logging.StreamHandler(), logging.FileHandler(data_dir / "planner.log", encoding="utf-8")],
    )
    LOG.info("🎿 Starting SkiPlan for %s Eastern. Loading resorts.yaml", run_time.date())
    starting_point, resorts, travel_config = load_config(ROOT / "resorts.yaml")
    LOG.info("📍 Loaded %d resorts for trips from %s", len(resorts), starting_point)
    estimates_from = travel_config["drive_estimates_from"]
    stay = lodging_stay(run_time.date(), args)
    searches = lodging_searches(resorts, *stay)
    lodging_report, lodging_terminal = lodging_sections(
        searches, stay, data_dir, args.open_airbnb,
    )
    cache = data_dir / "outlook.json"
    if args.snapshot:
        LOG.info("📂 Reading evidence snapshot from %s", args.snapshot)
        evidence = json.loads(args.snapshot.read_text())
    else:
        evidence = collect(resorts, run_time.date(), travel_config)
        if not any(item["weather"]["days"] for item in evidence["resorts"].values()):
            if cache.exists():
                LOG.warning("⚠️ Live Open-Meteo forecasts unavailable. Loading cached resort evidence from %s", cache)
                live_nws, live_regional = evidence["nws"], evidence["regional"]
                live_resorts = evidence["resorts"]
                evidence = json.loads(cache.read_text())["evidence"]
                for resort_id, entry in evidence["resorts"].items():
                    if resort_id in live_resorts:
                        live_report = live_resorts[resort_id]["conditions"]
                        if any(live_report.get(field) for field in ("date", "base_depth", "surface", "trails", "lifts")):
                            entry["conditions"] = live_report
                evidence["nws"] = live_nws
                if "start" in live_regional:
                    evidence["regional"] = live_regional
            else:
                LOG.warning("⚠️ Live Open-Meteo forecasts unavailable and no local cache exists")
            evidence["refresh_error"] = "Live weather unavailable. Showing the most recent local evidence available."
    saved_resorts = evidence["resorts"]
    evidence["resorts"] = {
        resort["id"]: saved_resorts.get(resort["id"], {
            "conditions": {"source": resort["report"], "note": "No snow report in this snapshot."},
            "weather": {"source": resort["report"], "days": {}},
        })
        for resort in resorts
    }
    LOG.info("🕒 Evidence dated %s", evidence["as_of"])
    log_coverage(resorts, evidence)
    LOG.info("🔎 Comparing four weekends for fresh snow, surface risks, open terrain and NWS travel windows")
    dates = [saturday + dt.timedelta(days=offset) for saturday in weekends(run_time.date()) for offset in range(2)]
    history = load_seasons(data_dir, resorts, dates, run_time.date(), None if args.snapshot else fetch)
    report, picks, terminal, summaries = render(resorts, evidence, run_time, starting_point, travel_config, history)
    live = args.snapshot is None and not evidence.get("refresh_error") and evidence["as_of"] == run_time.date().isoformat()
    if evidence["as_of"] != run_time.date().isoformat():
        LOG.warning("⚠️ Evidence is dated %s. Suppressing calendar picks for this run", evidence["as_of"])
        picks = []
    next_pick = next(iter(picks), None)
    if next_pick:
        LOG.info("🗓️ Calendar pick: %s on %s", next_pick["name"], next_pick["date"])
    else:
        LOG.info("🗓️ No ski day selected for the calendar")
    LOG.info("🧭 Applying booking rules to the forecast and NWS travel results")
    decision = advise(summaries, run_time, live)
    recommendation = recommendation_text(decision, evidence["as_of"])
    LOG.info("%s · %s", recommendation[0], recommendation[1])
    rows = calendar_rows(resorts, starting_point, estimates_from, summaries, stay[0], stay[1], searches)
    add_calendar_details(picks, rows, resorts, stay, run_time.date(),
                         decision["option"], recommendation[0])
    columns = calendar_weekends(resorts, starting_point, estimates_from, summaries, weekends(run_time.date())[:3],
                                run_time.date(), stay[2])
    generated_at = now()
    snow_reports = [evidence["resorts"][resort["id"]]["conditions"] for resort in resorts]
    write(args.output / MARKDOWN_NAME, calendar_markdown(
        columns, starting_point, evidence["as_of"], stay[2], snow_reports, generated_at=generated_at,
    ))
    LOG.info("🗓️ Wrote %s", MARKDOWN_NAME)
    if next_pick:
        event, ics = render_event(next_pick, evidence["as_of"], run_time)
        event_line = "🗓️  Tentative ski day available in SKI-EVENT.ics"
    else:
        event, ics = render_stay_event(stay, evidence["as_of"], run_time, starting_point, rows,
                                       f"{recommendation[0]} · {recommendation[1]}")
        event_line = "🗓️  Tentative Airbnb planning event available in SKI-EVENT.ics"
    write(args.output / "OUTLOOK.md", "\n".join([report, "## Airbnb condos", "", *lodging_report, ""]))
    write(args.output / "SKI-EVENT.md", event)
    write(args.output / "SKI-EVENT.ics", ics)
    LOG.info("%s", event_line)
    write(cache, json.dumps({"evidence": evidence, "picks": picks}, indent=2) + "\n")
    LOG.info("💾 Wrote OUTLOOK.md, SKI-EVENT.md and .build/outlook.json in %s", args.output)
    chosen = decision["option"]
    if not chosen and next_pick:
        chosen = next((option for week in summaries for option in week["options"]
                       if option["date"] == next_pick["date"] and option["resort"] == next_pick["name"]), None)
    road_links = " · ".join(f"[{name}]({url})" for name, url in ROAD_SOURCES.items())
    travel_lines = ["🚗 Check current road conditions before departure. Forecast points do not verify the entire drive."]
    if chosen and chosen.get("travel"):
        plan = chosen["travel"]
        LOG.info("🚗 Travel windows for %s on %s", chosen["resort"], chosen["date"])
        travel_results = travel_summary(plan)
        for line in travel_results:
            LOG.info("%s", line)
        recommendation.extend(travel_results)
        travel_lines.extend(f"- [NWS forecast: {name}]({url})" for name, url in plan["nws_sources"].items() if url)
        for leg in [plan["drive"][plan["arrival"]], plan["drive"][plan["return"]], plan["mountain"]]:
            for alert in leg.get("alerts", []):
                line = f"- [{alert['event']}]({alert['source']})"
                if line not in travel_lines:
                    travel_lines.append(line)
    else:
        recommendation.append("🏨 No driving window or lodging recommendation for an unselected ski day.")
        if not any(point.get("periods") for point in evidence.get("nws", {}).values()):
            recommendation.append("⚠️ Live NWS point forecasts unavailable. Check NWS and 511 before any travel.")
        else:
            recommendation.append("🚗 See OUTLOOK.md for NWS forecast and advisory details by date.")
    heading = f"🎿 SkiPlan · Travel from {starting_point}"
    week_lines = []
    for week in summaries:
        epic = [f"{option['resort']} {dt.date.fromisoformat(option['date']):%a}"
                for option in week["options"] if (option.get("powder") or {}).get("epic")]
        highlight = f" · {surface_label('epic')}: {', '.join(epic)}" if epic else ""
        week_lines.append(f"📅 {week['weekend']} · {week['coverage']}{highlight}")
        if week["condition_mix"]:
            week_lines.append(f"   {week['condition_mix']}")
    note = ["# SkiPlan travel recommendation", "", f"Starting point is {starting_point}.", "", *recommendation]
    note.extend(["", "## Driving destinations", "",
                 *drive_time_table(resorts, starting_point, estimates_from, markdown=True)])
    note.extend(["", "## Airbnb condos", "", *lodging_report])
    note.extend(["", "## Travel sources", "", *travel_lines, "", road_links, ""])
    context = evidence.get("nws_context")
    if context and context["as_of"] == run_time.date().isoformat():
        note.extend([f"[{context['name']}]({context['source']}) · {context['summary']}", ""])
    write(args.output / "AI-NOTES.md", "\n".join(note) + "\n")
    LOG.info("📄 Wrote AI-NOTES.md")
    publish_result = publish_if_configured(args.output)
    print("\n".join([heading, "", *recommendation, "", "🚗 Estimated drive times from " + starting_point,
                     *drive_time_table(resorts, starting_point, estimates_from), "", "🏠 Airbnb condos",
                     *lodging_terminal, "", *week_lines, "", event_line,
                     f"📄 Details in OUTLOOK.md and AI-NOTES.md · Calendar summary in {MARKDOWN_NAME}"]))
    if args.details:
        print(f"\n{terminal}")
    LOG.info("🏁 SkiPlan finished in %.1f seconds", time.monotonic() - timer)
    return 1 if publish_result is False else 0


if __name__ == "__main__":
    raise SystemExit(main())
