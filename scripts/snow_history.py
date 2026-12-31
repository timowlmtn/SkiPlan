"""Collect and compare three seasons of modeled weather at each resort."""

from bisect import bisect_left, bisect_right
from collections import Counter
import datetime as dt
import gzip
from hashlib import sha256
import json
import logging
from pathlib import Path
from statistics import median
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from snow_conditions import CONDITIONS, surface_label

LOG = logging.getLogger(__name__)
ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
SOURCE = "https://open-meteo.com/en/docs/historical-weather-api"
MODEL = "ecmwf_ifs"
SEASONS = 3
MATCH_DAYS = 7
MIN_DAYS_PER_SEASON = 10
ARCHIVE_FIELDS = {
    "temperature_2m": "temp",
    "snowfall": "snow",
    "rain": "rain",
    "wind_gusts_10m": "gust",
    "weather_code": "code",
    "wind_speed_10m": "wind",
}


def season_start(day):
    return day.year - (day.month < 7)


def archive_url(resorts, season, today):
    # Include both sides of the season boundary for analog windows and the 48-hour lookback.
    start = dt.date(season, 7, 1) - dt.timedelta(days=MATCH_DAYS + 3)
    end = min(dt.date(season + 1, 7, 1) + dt.timedelta(days=MATCH_DAYS + 1), today - dt.timedelta(days=1))
    return ARCHIVE + "?" + urlencode({
        "latitude": ",".join(str(resort["lat"]) for resort in resorts),
        "longitude": ",".join(str(resort["lon"]) for resort in resorts),
        "elevation": ",".join(str(resort["elevation_m"]) for resort in resorts),
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "models": MODEL,
        "hourly": ",".join(ARCHIVE_FIELDS),
        "timezone": "GMT",
        "timeformat": "unixtime",
        "temperature_unit": "fahrenheit",
        "precipitation_unit": "inch",
        "wind_speed_unit": "mph",
    })


def unpack_archive(raw, count):
    data = json.loads(raw)
    rows = data if isinstance(data, list) else [data]
    if len(rows) != count:
        raise ValueError("The historical archive returned an unexpected number of points.")
    for row in rows:
        hourly = row["hourly"]
        size = len(hourly["time"])
        if not size or any(len(hourly[key]) != size for key in ARCHIVE_FIELDS):
            raise ValueError("The historical archive returned incomplete hourly arrays.")
    return rows


def cache_archive(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(gzip.compress(raw.encode("utf-8")))
            stream.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def load_seasons(data_dir, resorts, dates, today, fetch=None):
    """Use a separate, immutable archive per season and configured set of mountain points."""
    active_seasons = {season_start(day) for day in dates}
    seasons = sorted({season - offset for season in active_seasons for offset in range(1, SEASONS + 1)})
    history = {resort["id"]: {} for resort in resorts}
    for season in seasons:
        url = archive_url(resorts, season, today)
        key = sha256(url.encode()).hexdigest()[:12]
        path = data_dir / "snow-history" / f"{season}-{season + 1}-{key}.json.gz"
        try:
            rows = unpack_archive(gzip.decompress(path.read_bytes()), len(resorts))
        except (OSError, ValueError, KeyError, TypeError, EOFError):
            if fetch is None:
                continue
            try:
                raw = fetch(url)
                rows = unpack_archive(raw, len(resorts))
            except (OSError, ValueError, KeyError, TypeError) as exc:
                LOG.warning("Historical snow data unavailable for %s–%s: %s", season, season + 1, exc)
                continue
            try:
                cache_archive(path, raw)
            except OSError as exc:
                LOG.warning("Could not cache snow history for %s–%s: %s", season, season + 1, exc)
            LOG.info("Downloaded %s–%s historical snow data for %d resorts.", season, season + 1, len(rows))
        for resort, row in zip(resorts, rows):
            history[resort["id"]][season] = row["hourly"]
    return history


def analog_weather(hourly, day, timezone):
    opening = int(dt.datetime.combine(day, dt.time(9), timezone).timestamp())
    timestamps = hourly["time"]
    first = bisect_left(timestamps, opening - 47 * 3600)
    last = bisect_right(timestamps, opening + 6 * 3600)
    hours = {
        str(timestamps[i]): {"showers": 0} | {field: hourly[key][i] for key, field in ARCHIVE_FIELDS.items()}
        for i in range(first, last)
    }
    # The archive's rain field already includes liquid convective precipitation.
    return {"days": {day.isoformat(): {"historical": True}}, "hours": hours}


def project_day(seasons, target, timezone, assess):
    samples = []
    first_season = season_start(target)
    for offset in range(1, SEASONS + 1):
        hourly = seasons.get(first_season - offset)
        if hourly is None:
            return None
        try:
            center = target.replace(year=target.year - offset)
        except ValueError:
            center = target.replace(year=target.year - offset, day=28)
        analogs = []
        for delta in range(-MATCH_DAYS, MATCH_DAYS + 1):
            day = center + dt.timedelta(days=delta)
            _, _, _, quality = assess(day, analog_weather(hourly, day, timezone), {}, 0, timezone)
            if quality is not None:
                analogs.append(quality)
        if len(analogs) < MIN_DAYS_PER_SEASON:
            return None
        samples.append(analogs)

    # Give every season equal influence even if a few hourly observations are missing.
    shares = {rating: 0.0 for rating in CONDITIONS}
    for analogs in samples:
        for rating, count in Counter(sample["surface"] for sample in analogs).items():
            shares[rating] += count / len(analogs)
    return {
        "surface": max(shares, key=shares.get),
        "snow_in": median(median(sample["snow_by_open_in"] for sample in analogs) for analogs in samples),
        "high_f": median(median(sample["ski_high_f"] for sample in analogs) for analogs in samples),
        "favorable_days": sum(not sample["weather_blocked"] for analogs in samples for sample in analogs),
        "sample_days": sum(map(len, samples)),
    }


def weak_start(report, run_date, target):
    """Flag a dated thin or sparsely open start as current context for nearby projections."""
    if not report.get("date") or not 0 <= (target - run_date).days <= 21:
        return None
    age = (run_date - dt.date.fromisoformat(report["date"])).days
    if not 0 <= age <= 2:
        return None
    if (lifts := report.get("lifts")) and lifts[0] == 0:
        return f"no lifts open on {report['date']}"
    if (trails := report.get("trails")) and trails[1] and trails[0] / trails[1] < 0.25:
        return f"{trails[0]}/{trails[1]} trails open on {report['date']}"
    return None


def describe_projection(projection):
    return (
        f"{surface_label(projection['surface'])} · 3-season projection"
        f" · {projection['snow_in']:.1f} in median fresh snow by 9 am"
        f" · {projection['high_f']:.0f}°F median ski-hour high"
        f" · {projection['favorable_days']}/{projection['sample_days']} analog days met snow and weather rules"
    )
