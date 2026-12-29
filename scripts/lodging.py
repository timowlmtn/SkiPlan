"""Prepare Airbnb browser searches and compare manually entered stay totals."""
import csv
import datetime as dt
from decimal import Decimal, InvalidOperation
import logging
import re
from urllib.parse import quote, urlencode, urlsplit
import webbrowser

from drive_times import saved_drive_minutes

LOG = logging.getLogger(__name__)
QUOTE_FIELDS = {"resort", "check_in", "check_out", "adults", "name", "total_usd", "url"}


def lodging_searches(resorts, starting_point, estimates_from, check_in, check_out, adults):
    # These parameters reproduce the filters selected in Airbnb's search form.
    query = urlencode({
        "checkin": check_in, "checkout": check_out, "adults": adults,
        "kg_and_tags[]": "Tag:681",  # Ski-in/ski-out
        "room_types[]": "Entire home/apt",
        "l2_property_type_ids[]": 3,  # Apartment (includes condos)
    })
    searches = {}
    for resort in resorts:
        minutes = saved_drive_minutes(resort, starting_point, estimates_from)
        if minutes is not None and minutes > 120:
            place = quote(resort["place"].replace(", ", "--").replace(" ", "-"), safe="-")
            searches[resort["id"]] = (resort["name"], f"https://www.airbnb.com/s/{place}--United-States/homes?{query}")
    return searches


def read_quotes(path, searches, check_in, check_out, adults):
    rows = []
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if not QUOTE_FIELDS.issubset(reader.fieldnames or []):
                LOG.warning("⚠️ Airbnb quotes CSV is missing required columns: %s", ", ".join(sorted(QUOTE_FIELDS)))
                return []
            for entry in reader:
                resort = entry["resort"]
                if resort not in searches or (entry["check_in"], entry["check_out"], entry["adults"]) != (
                    str(check_in), str(check_out), str(adults)
                ):
                    continue
                try:
                    price = Decimal(entry["total_usd"] or "")
                    location = urlsplit(entry["url"] or "")
                except (InvalidOperation, ValueError):
                    LOG.warning("⚠️ Invalid Airbnb price or URL on CSV line %d", reader.line_num)
                    continue
                name = (entry["name"] or "").strip()
                if (not name or not price.is_finite() or price <= 0 or location.scheme != "https"
                        or location.netloc not in {"www.airbnb.com", "airbnb.com"}
                        or not re.fullmatch(r"/rooms/[0-9]+/?", location.path)):
                    LOG.warning("⚠️ Invalid Airbnb listing on CSV line %d", reader.line_num)
                    continue
                url = f"https://www.airbnb.com{location.path}?" + urlencode(
                    {"check_in": check_in, "check_out": check_out, "adults": adults}
                )
                rows.append((price, searches[resort][0], name, url))
    except FileNotFoundError:
        return []
    except (OSError, csv.Error, UnicodeError):
        LOG.warning("⚠️ Could not read Airbnb quotes from %s", path)
        return []
    return sorted(rows)


def lodging_stay(run_date, args):
    check_in = args.airbnb_check_in or run_date + dt.timedelta(days=(4 - run_date.weekday()) % 7)
    check_out = args.airbnb_check_out or check_in + dt.timedelta(days=2)
    adults = args.airbnb_adults
    if check_in < run_date or check_out <= check_in or adults < 1:
        raise SystemExit("Airbnb dates must be current or future, checkout must follow check-in, and adults must be positive.")
    return check_in, check_out, adults


def stay_label(check_in, check_out, adults):
    party = f"{adults} {'adult' if adults == 1 else 'adults'}"
    return f"{check_in:%b %d} to {check_out:%b %d, %Y} · {party}"


def lodging_sections(searches, stay, data_dir, open_airbnb=False):
    if not searches:
        message = "No resorts have a saved drive estimate over two hours from this starting point."
        return [message], [message]

    path = data_dir / "airbnb-quotes.csv"
    rows = read_quotes(path, searches, *stay)
    dates = stay_label(*stay)
    LOG.info("🏠 Prepared %d Airbnb searches and found %d saved quotes for %s", len(searches), len(rows), dates)
    markdown = [dates, "", "| Resort | Airbnb search |", "| --- | --- |",
                *(f"| {name} | [Open search]({url}) |" for name, url in searches.values()), "",
                "Searches apply Airbnb’s **Ski-in/Ski-out**, **Entire home**, and **Apartment** filters. "
                "Confirm each condo has ski access to the intended resort."]
    terminal = [dates]
    if rows:
        markdown += ["", "| Resort | Condo | Saved stay total (USD) |", "| --- | --- | ---: |"]
        for price, resort, name, url in rows:
            label = re.sub(r"([\\|\[\]<>])", r"\\\1", name)
            markdown.append(f"| {resort} | [{label}]({url}) | ${price:,.2f} |")
            terminal.append(f"${price:,.2f}  {resort} · {name}")
    else:
        message = "No saved condo quotes for these dates and guests. Use the Airbnb searches to check prices."
        markdown += ["", message]
        terminal.append(message)

    if open_airbnb:
        for name, url in searches.values():
            if not webbrowser.open_new_tab(url):
                LOG.warning("⚠️ Could not open Airbnb for %s. Use the link in OUTLOOK.md", name)
    return markdown, terminal
