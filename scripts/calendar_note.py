"""Preview or publish the current SkiPlan pick."""
import argparse
import datetime as dt
import fcntl
import json
import platform
import subprocess

from forecast import now
from ski_event import ROOT, notes, project_url, title


def calendar_executable():
    build = ROOT / ".build"
    binary = build / "ski-calendar"
    source = ROOT / "scripts/calendar.swift"
    plist = ROOT / "scripts/calendar-info.plist"
    if not binary.exists() or max(path.stat().st_mtime_ns for path in (source, plist)) > binary.stat().st_mtime_ns:
        subprocess.run([
            "swiftc", "-module-cache-path", str(build / "swift-cache"),
            "-target", f"{platform.machine()}-apple-macos14.0",
            "-Xlinker", "-sectcreate", "-Xlinker", "__TEXT", "-Xlinker", "__info_plist",
            "-Xlinker", str(plist), "-o", str(binary), str(source),
        ], cwd=ROOT, check=True)
    return binary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--link", action="store_true")
    parser.add_argument("--calendar", default="", help="Exact calendar name. Defaults to the system calendar for new events.")
    args = parser.parse_args()
    if args.link:
        print(project_url())
        return
    data = ROOT / ".build/outlook.json"
    if not data.exists():
        raise SystemExit("Run make first.")
    with (data.parent / "calendar.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        result = json.loads(data.read_text())
        current_time = now()
        today = current_time.date()
        evidence = result["evidence"]
        if evidence["as_of"] != today.isoformat():
            raise SystemExit("Refresh the outlook before using the calendar. The evidence is from " + evidence["as_of"] + ".")
        for pick in result["picks"]:
            date = dt.date.fromisoformat(pick["date"])
            in_range = today <= date <= today + dt.timedelta(days=7)
            morning = date != today or current_time.hour < 9
            if in_range and morning and pick.get("reason"):
                break
        else:
            print("No ski day qualifies. See CALENDAR-OUTLOOK.md to choose dates or import the tentative stay from SKI-EVENT.ics.")
            return
        event_title = title(pick)
        event_notes = notes(pick, evidence["as_of"])
        if not args.apply:
            print(f"{date} · {event_title}\n{event_notes}")
            return
        subprocess.run([
            str(calendar_executable()), args.calendar, date.isoformat(), pick["weekend"],
            event_title, pick["place"], event_notes, project_url(),
        ], check=True)


if __name__ == "__main__":
    main()
