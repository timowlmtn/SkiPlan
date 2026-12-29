"""Forward-looking NWS checks for ski hours and sampled driving windows."""
import datetime as dt
import json
import re
from urllib.parse import urlencode, urlparse

API = "https://api.weather.gov"
ROAD_SOURCES = {
    "RIDOT": "https://511.dot.ri.gov/",
    "Mass511": "https://www.mass511.com/",
    "New England 511 (VT/NH)": "https://newengland511.org/",
}
POWDER_SOURCES = {
    "OpenSnow · Perfect Powder": "https://opensnow.com/news/post/perfect-powder-explained",
    "OnTheSnow · Snowflake and powder quality": "https://www.onthesnow.com/news/what-does-a-perfect-snowflake-look-like/",
    "OnTheSnow · Freeze/thaw and snow surfaces": "https://www.onthesnow.com/news/spring-skiing-how-to-find-the-best-spring-snow/",
}
WINTER_EVENTS = re.compile(r"winter (?:storm|weather)|blizzard|ice storm|snow|sleet|freez|high wind|wind advisory|flood|cold", re.I)
SEVERE_FORECAST = re.compile(r"heavy snow|blizzard|whiteout|blowing snow|freezing (?:rain|drizzle)|ice pellets|sleet|snow squall", re.I)
CAUTION_FORECAST = re.compile(r"snow|rain|wintry mix|fog", re.I)


def nws_point(point, fetch):
    coords = f"{point['lat']:.4f},{point['lon']:.4f}"
    source = "https://forecast.weather.gov/MapClick.php?" + urlencode({"lat": point["lat"], "lon": point["lon"]})
    result = {"name": point["name"], "source": source}
    try:
        metadata = json.loads(fetch(f"{API}/points/{coords}"))["properties"]
        hourly = metadata["forecastHourly"]
        if urlparse(hourly).netloc != "api.weather.gov" or not hourly.startswith("https://"):
            raise ValueError("unexpected NWS forecast origin")
        result["periods"] = json.loads(fetch(hourly))["properties"]["periods"]
    except (OSError, ValueError, KeyError, TypeError):
        result["forecast_error"] = True
    try:
        url = f"{API}/alerts/active?" + urlencode({"point": coords})
        features = json.loads(fetch(url))["features"]
        result["alerts"] = [
            {key: item["properties"].get(key) for key in ("event", "onset", "effective", "ends", "expires", "headline", "instruction")}
            | {"source": item.get("id") or url}
            for item in features if WINTER_EVENTS.search(item["properties"]["event"])
        ]
    except (OSError, ValueError, KeyError, TypeError):
        result["alerts_error"] = True
    return result


def travel_points(config, resort):
    route = [config["waypoints"][name] for name in resort.get("route", [])]
    resort_point = {key: resort[key] for key in ("name", "lat", "lon")}
    return [config["departure"], *route, resort_point]


def overlaps(start, end, valid_from, valid_until):
    if not valid_from or not valid_until:
        return False
    return dt.datetime.fromisoformat(valid_from) < end and dt.datetime.fromisoformat(valid_until) > start


def window(points, day, first, last, now):
    start = dt.datetime.combine(day, dt.time(first), tzinfo=now.tzinfo)
    end = dt.datetime.combine(day, dt.time(last), tzinfo=now.tzinfo)
    label = f"{day:%a %b %d} {first:02d}:00–{last:02d}:00 ET"
    if end <= now:
        return {"window": label, "level": "unknown", "complete": False, "findings": ["Window already passed."]}
    start = max(start, now)
    severe, caution, missing = [], [], []
    conditions = []
    alerts = []
    for point in points:
        name = point["name"]
        matches = [period for period in point.get("periods", []) if overlaps(
            start, end, period.get("startTime"), period.get("endTime")
        )]
        cursor = start
        for period in sorted(matches, key=lambda row: row["startTime"]):
            if dt.datetime.fromisoformat(period["startTime"]) <= cursor:
                cursor = max(cursor, dt.datetime.fromisoformat(period["endTime"]))
        if cursor < end or "alerts" not in point:
            missing.append(f"{name}: forecast or alerts unavailable for the full window")
        descriptions = sorted({period.get("shortForecast", "").strip() for period in matches} - {""})
        if descriptions:
            conditions.append(f"{name}: {', '.join(descriptions)}")
        high_risk = [text for text in descriptions if SEVERE_FORECAST.search(text)]
        if high_risk:
            severe.append(f"{name}: {', '.join(high_risk)} forecast")
        else:
            wet = [text for text in descriptions if CAUTION_FORECAST.search(text)]
            if wet:
                caution.append(f"{name}: {', '.join(wet)} forecast")
        for alert in point.get("alerts", []):
            if not overlaps(start, end, alert.get("onset") or alert.get("effective"), alert.get("ends") or alert.get("expires")):
                continue
            event = alert["event"]
            findings = severe if "warning" in event.lower() else caution
            findings.append(f"{name}: {event}")
            if not any(item["source"] == alert["source"] for item in alerts):
                alerts.append(alert)
    level = "avoid" if severe else "caution" if caution else "unknown" if missing else "no flag"
    return {"window": label, "level": level, "complete": not missing,
            "findings": list(dict.fromkeys(severe + caution + missing)),
            "conditions": conditions, "alerts": alerts}


def itinerary(config, resort, date, nws, now):
    samples = travel_points(config, resort)
    points = [nws.get(p["name"], {"name": p["name"]}) for p in samples]
    yesterday, tomorrow = date - dt.timedelta(days=1), date + dt.timedelta(days=1)
    drive = {
        "same_day_arrival": window(points, date, 5, 10, now),
        "night_before_arrival": window(points, yesterday, 12, 20, now),
        "same_day_return": window(points, date, 15, 21, now),
        "next_day_return": window(points, tomorrow, 9, 16, now),
    }
    ski = window(points[-1:], date, 9, 15, now)
    arrive = "same_day_arrival"
    leave = "same_day_return"
    before = drive["night_before_arrival"]["level"] == "no flag"
    after = drive["next_day_return"]["level"] == "no flag"
    if before and (resort.get("prefer_overnight") or drive[arrive]["level"] != "no flag"):
        arrive = "night_before_arrival"
    if after and drive[leave]["level"] != "no flag":
        leave = "next_day_return"
    selected = drive[arrive], drive[leave]
    nights = []
    if all(leg["level"] == "no flag" for leg in selected):
        if arrive == "night_before_arrival":
            nights.append(yesterday.strftime("%a %b %d"))
        if leave == "next_day_return":
            nights.append(date.strftime("%a %b %d"))
        lodging = "Stay " + " and ".join(nights) if nights else "Day trip"
    else:
        lodging = "Hold lodging until both drive windows can be verified"
    return {
        "bookable": all(leg["level"] == "no flag" for leg in selected)
                    and ski["complete"] and ski["level"] in {"no flag", "caution"}
                    and not ski.get("alerts")
                    and not any(re.search(r"\brain\b|wintry mix", text, re.I) for text in ski.get("conditions", [])),
        "lodging": lodging, "nights": nights, "arrival": arrive, "return": leave, "drive": drive,
        "mountain": ski, "nws_sources": {p["name"]: p.get("source") for p in points},
    }


def travel_summary(plan):
    outbound, inbound = (plan["drive"][plan[leg]] for leg in ("arrival", "return"))
    mountain = plan["mountain"]
    lines = [
        f"🏨 {plan['lodging']}.",
        f"🚗 Outbound {outbound['window']} ({outbound['level']}); return {inbound['window']} ({inbound['level']}).",
    ]
    for leg in (outbound, inbound, mountain):
        if leg["findings"]:
            lines.append(f"⚠️ {leg['window']}: " + "; ".join(leg["findings"][:3]) + ".")
    if mountain.get("conditions"):
        lines.append("🏔️ NWS ski-hour forecast: " + "; ".join(mountain["conditions"]) + ".")
    return lines
