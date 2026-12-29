"""Translate SkiPlan's existing weather signals into forecast surface labels."""
from collections import Counter

# Roughly worst to best for SkiPlan's fresh-snow preference. Unknown is separate.
CONDITIONS = {
    "hard_pass": ("🛑", "Hard pass", "Freezing precipitation or thunderstorms."),
    "rink": ("🧊", "Skating-rink risk", "Rain or thaw followed by a freeze."),
    "dust_on_crust": ("🧊", "Dust-on-crust risk", "A refreeze signal and a little fresh snow below the 2 in minimum."),
    "rain": ("🌧️", "Soggy slog", "Rain during ski hours."),
    "slop": ("🥔", "Veritable slop risk", "Above freezing during ski hours. Think mashed potatoes."),
    "wind": ("💨", "Wind-whipped", "Forecast ski-hour gusts reach 35 mph or higher."),
    "cold": ("🥶", "Deep freeze", "The ski-hour high stays below 10°F."),
    "little_new_snow": ("⛷️", "Groomer gamble", "Less than 2 in of fresh snow by opening."),
    "fresh": ("🎿", "Fresh turns", "At least 2 in by opening with favorable ski-hour weather."),
    "powder": ("☁️", "Soft powder potential", "At least 2 in with cold, light-wind snowfall."),
    "epic": ("🏔️", "Epic blower potential", "At least 8 in with cold, light-wind snowfall and favorable ski-hour weather."),
    "unverified": ("❔", "Surface unverified", "Hourly coverage is too thin to rate the surface."),
}


def surface_rating(*, freezing_precip, thunder, refreeze, snow, fresh, slush, rain, gusty, cold, dry_powder, epic):
    if freezing_precip or thunder:
        return "hard_pass"
    if refreeze:
        return "dust_on_crust" if 0 < snow and not fresh else "rink"
    if rain:
        return "rain"
    if slush:
        return "slop"
    if gusty:
        return "wind"
    if cold:
        return "cold"
    if not fresh:
        return "little_new_snow"
    if epic:
        return "epic"
    return "powder" if dry_powder else "fresh"


def surface_label(rating):
    icon, label, _ = CONDITIONS[rating]
    return f"{icon} {label}"


def condition_mix(options):
    counts = Counter(option["surface"] for option in options if option["daily_weather"])
    return " · ".join(f"{surface_label(rating)} ×{counts[rating]}" for rating in CONDITIONS if counts[rating])
