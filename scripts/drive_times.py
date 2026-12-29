"""Display saved planning estimates and links to browser directions."""
from urllib.parse import urlencode


def saved_drive_minutes(resort, starting_point, estimates_from):
    if starting_point.casefold() == estimates_from.casefold():
        return resort.get("drive_minutes")
    return None


def drive_duration(minutes):
    if minutes is None:
        return "Check directions"
    hours, remainder = divmod(minutes, 60)
    return f"{hours} hr {remainder:02d} min" if hours else f"{remainder} min"


def drive_time_table(resorts, starting_point, estimates_from, *, markdown=False):
    rows = []
    for resort in resorts:
        minutes = saved_drive_minutes(resort, starting_point, estimates_from)
        duration = drive_duration(minutes)
        if markdown:
            address = resort.get("drive_to") or f"{resort['name']}, {resort['place']}"
            query = urlencode({"api": 1, "origin": starting_point, "destination": address, "travelmode": "driving"})
            directions = f"[Google Maps](https://www.google.com/maps/dir/?{query})"
            rows.append(f"| {resort['name']} | {address} | {duration} | {directions} |")
        else:
            rows.append((resort["name"], duration))

    note = "Rounded planning estimates. Open directions for up-to-date routing and drive times."
    if markdown:
        return ["| Destination | Driving address | One-way estimate | Directions |",
                "| --- | --- | ---: | --- |", *rows, "", note]

    width = max(len("Destination"), *(len(name) for name, _ in rows))
    return [f"{'Destination':<{width}}  One-way estimate", f"{'─' * width}  {'─' * 16}",
            *(f"{name:<{width}}  {duration}" for name, duration in rows), note]
