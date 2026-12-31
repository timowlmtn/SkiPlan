"""Choose a booking verdict from the planner's weather, terrain and travel checks."""
import datetime as dt

from snow_conditions import surface_label

BOOKING_DAYS = 3
RECHECK = "Recheck the resort report and NWS travel forecast before paying."


def ranking_key(score, date, resort):
    return tuple(-value for value in score), date, resort


def advise(weekends, run_time, live):
    if not live:
        return {
            "verdict": "HOLD", "option": None,
            "reason": "Current live forecast evidence is unavailable for this run.",
            "recheck": "Refresh the live forecasts before paying for travel.",
        }

    today = run_time.date()
    first_day = today if run_time.hour < 9 else today + dt.timedelta(days=1)
    first_date = first_day.isoformat()
    upcoming = [
        [option for option in week["options"] if option["date"] >= first_date and not option.get("watch_only")]
        for week in weekends
    ]
    upcoming = [week for week in upcoming if week]
    qualified = sorted(
        (option for week in upcoming for option in week if option["score"] is not None),
        key=lambda option: ranking_key(option["score"], option["date"], option["resort"]),
    )
    within_booking_window = [
        option for option in qualified
        if (dt.date.fromisoformat(option["date"]) - today).days <= BOOKING_DAYS
    ]
    for option in within_booking_window:
        if option["travel"] and option["travel"]["bookable"]:
            return {
                "verdict": "BOOK", "option": option,
                "reason": option["snow_and_temperature"],
                "recheck": RECHECK,
            }

    if within_booking_window:
        option = within_booking_window[0]
        return {
            "verdict": "HOLD", "option": option,
            "reason": (f"{surface_label(option['surface'])}. The ski conditions qualify. "
                       "NWS checks flagged a risk or coverage gap in the sampled travel or ski windows."),
            "recheck": RECHECK,
        }

    if qualified:
        option = qualified[0]
        return {
            "verdict": "HOLD", "option": option,
            "reason": (f"{surface_label(option['surface'])}. The ski conditions qualify. "
                       f"The date is outside the {BOOKING_DAYS}-day booking window."),
            "recheck": f"Run SkiPlan again within {BOOKING_DAYS} days of the ski date.",
        }

    next_weekend = next((week for week in upcoming if week), [])
    later_watch = any(
        option["powder"] and not option["powder"]["weather_blocked"]
        for week in upcoming[1:] for option in week
    )
    if next_weekend and all(option["powder"] and option["powder"]["weather_blocked"]
                            for option in next_weekend) and not later_watch:
        closest = max(next_weekend, key=lambda option: option["powder"]["snow_by_open_in"])
        return {
            "verdict": "SKIP", "option": None,
            "reason": (f"Forecast weather rules out all {len(next_weekend)} upcoming resort-days. "
                       f"{closest['resort']} has the most new snow. {surface_label(closest['surface'])} · "
                       f"{closest['warnings'][0]}."),
            "recheck": "Run SkiPlan again when the forecast shows better snow or surface conditions.",
        }

    return {
        "verdict": "HOLD", "option": None,
        "reason": "No ski day qualifies with the current evidence. Recheck as snow, surface and terrain reports update.",
        "recheck": RECHECK,
    }


def recommendation_text(decision, checked):
    labels = {"BOOK": "✅ Book travel", "HOLD": "⏳ Hold off on booking", "SKIP": "⛔ Skip booking"}
    headline = labels[decision["verdict"]]
    choice = decision["option"]
    if choice:
        day = dt.date.fromisoformat(choice["date"])
        headline += f" · {choice['resort']}, {day:%a %b %d}"
    return [
        headline, decision["reason"], f"🔄 {decision['recheck']}",
        f"🕒 Evidence checked {checked} Eastern",
    ]
