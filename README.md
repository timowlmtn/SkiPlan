# SkiPlan

SkiPlan compares four weekends for lift-served downhill skiing. Set `starting_point` in [resorts.yaml](resorts.yaml) to your departure city. It defaults to Lincoln, RI and appears in the outlook and AI booking recommendation. The same file controls resort order, weather points and trip labels. Trip labels are planning estimates.

## Run from this folder

```sh
make
```

The Python planner sends a compact summary of snow, surface risks and terrain to `codex exec`. It prints a **Book travel**, **Hold off on booking**, or **Skip booking** recommendation and saves the explanation in [AI-NOTES.md](AI-NOTES.md). The detailed comparison is in [OUTLOOK.md](OUTLOOK.md). The planner also writes SKI-EVENT.md and creates SKI-EVENT.ics when a ski day qualifies.

Progress and warnings appear in the terminal and are appended to `.build/planner.log`. Run `python3 scripts/forecast.py --verbose` to also log coverage for each resort and NWS point.

Use Python 3.10+ with timezone data, Make, and Ruby’s standard library for YAML. Sign in to Codex for AI recommendations. The planner uses `CODEX` when set, then `codex` on PATH, then the CLI bundled with the Mac desktop app. An unavailable CLI yields a labeled Python fallback.

A **Book travel** verdict requires fresh weather data, a qualifying day within three days and usable NWS travel windows. The four-week outlook shows later dates to watch. Run `python3 scripts/forecast.py --details` to also show the full weather comparison in the terminal.

## Fresh-snow rules

- A Saturday or Sunday qualifies within seven days if the model estimates at least **2 inches of new snow in the 48 hours ending at 9 am** and temperatures stay at or below **32°F from 9 am to 3 pm Eastern**. Hours after opening do not count toward that fresh-snow minimum.
- Rain while skiing, freezing precipitation, or rain or thaw followed by freezing within the checked window excludes the day. Warnings show the reason in the table. The ice flag is inferred from weather, so check the latest resort surface report before leaving.
- The terrain report must be dated within two days and show at least 25% of trails and one lift open. Gusts of 35 mph or higher, thunderstorms, or a ski-hour high below 10°F also exclude the day. Rank by fresh snow first, then open terrain and lower gusts.
- Extended daily forecasts and the [NOAA CPC Week 3–4 outlook](https://www.cpc.ncep.noaa.gov/products/predictions/WK34/) are watchlist guidance. Incomplete hourly evidence cannot qualify a day. [Open-Meteo weather variables](https://open-meteo.com/en/docs)

Open **SKI-EVENT.md** for the earliest qualifying weekend's best day or a no-event result. Import **SKI-EVENT.ics** to put a qualifying day on your calendar.

## Powder and winter travel

- **Epic powder potential** means at least 8 inches before 9 am, with cold snow and light sustained mountain wind while it falls. The planner uses 28°F and 15 mph as practical screening thresholds, plus the existing rain, slush and refreeze exclusions. This estimates likely powder quality from weather. It does not measure snow density. [OpenSnow’s powder guidance](https://opensnow.com/news/post/perfect-powder-explained) · [OnTheSnow’s surface guidance](https://www.onthesnow.com/news/spring-skiing-how-to-find-the-best-spring-snow/)
- The [NWS API](https://www.weather.gov/documentation/services-web-api) provides hourly forecasts and active alerts for sampled departure, route and resort points. The planner matches them to future ski hours plus the drive the morning of, the afternoon/evening before, the same-day return and the next-day return. A storm warning rules out that window. It suggests one or two nights only when both selected drives have complete coverage and no flagged conditions. Leave room to recheck road closures and restrictions on the [RI map](https://511.dot.ri.gov/), [Mass511](https://www.mass511.com/) and [New England 511](https://newengland511.org/).
- In resorts.yaml, update departure_point if you change the starting city. Waypoints sample likely corridors and are editable per resort. The checked points and time windows do not establish that your whole route will be passable.
- Each run records the Codex outcome in .build/codex-runs.jsonl with the start time, elapsed time, exit code when available, verdict, and fallback reason. Set SKIPLAN_NWS_USER_AGENT if you want to provide a contact string to NWS.

## Open it from Calendar or chat

The event URL opens a new local SkiPlan chat in the Mac desktop app and fills its composer. Send the prompt to run it. In this project chat you can also ask, “Which mountain has the most terrain for this Saturday?” or “If I stay closer to Lincoln, how does Wachusett compare?” [Codex deep-link documentation](https://learn.chatgpt.com/docs/app/commands#deep-links)

