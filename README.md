# SkiPlan

SkiPlan compares four weekends for lift-served downhill skiing. Set `starting_point` in [resorts.yaml](resorts.yaml) to your departure city. It defaults to Lincoln, RI and appears in the outlook and booking recommendation. The same file controls resort order, weather points and trip labels. Trip labels are planning estimates.

## Run from this folder

```sh
make requirements
make
```

The Python planner applies the snow, terrain and travel rules to produce a **Book travel**, **Hold off on booking**, or **Skip booking** recommendation and saves the explanation in [AI-NOTES.md](AI-NOTES.md). The detailed comparison is in [OUTLOOK.md](OUTLOOK.md). The planner also writes [SKI-EVENT.md](SKI-EVENT.md) and exports `SKI-EVENT.ics` for optional import.

Progress and results appear in the terminal and are appended to `.build/planner.log`. Look for ❄️ forecast coverage, 🏔️ epic powder potential, 🚗 travel windows and the booking verdict. Run `python3 scripts/forecast.py --verbose` to also see resort-day weather and warnings, plus detailed source coverage.

Use Python 3.10+ and Make. `make requirements` installs the Python dependencies in `.venv` by default. Set `PYTHON` to use another environment.

- **Book travel** requires fresh weather data, a qualifying day within three days and usable NWS windows for both drives and ski hours. The planner ranks bookable days by the same rules as the weekend outlook.
- **Hold off on booking** covers incomplete evidence, blocked or unverified travel windows, and qualifying ski days outside the booking window.
- **Skip booking** means forecast weather rules out every upcoming weekend option and the later forecasts show no credible alternative.

Run `python3 scripts/forecast.py --details` to also show the full weather comparison in the terminal.

## Drive times

`make` shows the one-way planning estimates in the terminal. The Markdown reports add Google Maps directions for checking drive times in your browser. Update `drive_minutes` and `drive_to` in `resorts.yaml` as needed. If you change the starting point, update the estimates and `drive_estimates_from` together. Maps opens with the current starting point even when the saved estimates apply to a different city.

## Airbnb condo searches

The reports include Airbnb searches for every resort in `resorts.yaml`. Use `City, State` for U.S. resorts and `City, Region, Country` for resorts elsewhere. The links open with **Ski-in/Ski-out**, **Entire home**, and **Apartment** selected. The default stay is Friday to Sunday for two adults. Confirm that the condo provides ski access to the intended resort.

```sh
python3 scripts/forecast.py --open-airbnb
```

Use `--airbnb-check-in`, `--airbnb-check-out`, and `--airbnb-adults` to change the stay. Dates use `YYYY-MM-DD`.

To compare prices across resorts, save quotes you check in the browser in `.build/airbnb-quotes.csv`. Enter the full stay price in USD as a number without a dollar sign, and use the resort ID from `resorts.yaml`. SkiPlan displays quotes matching the requested dates and guest count in ascending price order.

```csv
resort,check_in,check_out,adults,name,total_usd,url
jay-peak,2027-01-01,2027-01-03,2,Example slopeside condo,385.00,https://www.airbnb.com/rooms/123456
```

## Fresh-snow rules

- A Saturday or Sunday qualifies within seven days if the model estimates at least **2 inches of new snow in the 48 hours ending at 9 am** and temperatures stay at or below **32°F from 9 am to 3 pm Eastern**. Hours after opening do not count toward that fresh-snow minimum.
- Rain while skiing, freezing precipitation, or rain or thaw followed by freezing within the checked window excludes the day. Warnings show the reason in the table. The ice flag is inferred from weather, so check the latest resort surface report before leaving.
- The terrain report must be dated within two days and show at least 25% of trails and one lift open. Gusts of 35 mph or higher, thunderstorms, or a ski-hour high below 10°F also exclude the day. Rank by fresh snow first, then open terrain and lower gusts.
- Extended daily forecasts and the [NOAA CPC Week 3–4 outlook](https://www.cpc.ncep.noaa.gov/products/predictions/WK34/) are watchlist guidance. Incomplete hourly evidence cannot qualify a day. [Open-Meteo weather variables](https://open-meteo.com/en/docs)

Open **SKI-EVENT.md** to review the earliest qualifying weekend's best day or the tentative Airbnb stay dates before importing.

## Three-season projections

When reliable hourly forecasts are unavailable, SkiPlan estimates the likely surface using three prior seasons of [Open-Meteo ECMWF IFS historical weather](https://open-meteo.com/en/docs/historical-weather-api). The archive supplies hourly gridded weather at each configured resort. SkiPlan caches it in `.build/snow-history`.

For each future ski date, SkiPlan compares the same calendar date plus or minus seven days in each season. It applies the usual 48-hour fresh-snow and local 9 am–3 pm weather rules to each matched day. Each season has equal weight in the most common surface rating and the median snow and temperature figures. Neighboring days can share the same storm, and the archive does not capture grooming or actual terrain openings. A recent snow report showing under 25% open trails or no lifts triggers a thin-start flag within the next 21 days. Historical projections never qualify a ski day or trigger a booking recommendation.

## Powder and winter travel

- The [forecast surface scale](OUTLOOK.md#forecast-surface-scale) runs from **Hard pass**, **Skating-rink risk** and **Veritable slop risk** through **Groomer gamble**, **Fresh turns** and **Epic blower potential**. The labels describe the forecast. Snow, terrain and NWS travel checks determine the booking verdict. Use resort reports for observed surfaces such as corn, death cookies and grooming. [POWDER’s snow-report guide](https://www.powder.com/how-to/how-to-read-a-snow-report) · [SKI’s ode to bad snow](https://www.skimag.com/adventure/ode/skiing-bad-snow-conditions/) · [SKI’s guide to spring corn](https://www.skimag.com/performance/instruction/spring-skiing-tips)
- **Epic blower potential** means at least 8 inches before 9 am, with cold snow and light sustained mountain wind while it falls. The planner uses 28°F and 15 mph as practical screening thresholds, plus the existing rain, slush and refreeze exclusions. These inputs estimate powder quality from weather. [OpenSnow’s powder guidance](https://opensnow.com/news/post/perfect-powder-explained) · [POWDER’s surprise powder day](https://www.powder.com/news/palisades-tahoe-surprise-powder-day)
- The [NWS API](https://www.weather.gov/documentation/services-web-api) provides hourly forecasts and active alerts for sampled departure, route and resort points. The planner matches them to future ski hours plus the drive the morning of, the afternoon/evening before, the same-day return and the next-day return. A storm warning rules out that window. It suggests one or two nights only when both selected drives have complete coverage and no flagged conditions. Leave room to recheck road closures and restrictions on the [RI map](https://511.dot.ri.gov/), [Mass511](https://www.mass511.com/) and [New England 511](https://newengland511.org/).
- In resorts.yaml, update departure_point if you change the starting city. Waypoints sample likely corridors and are editable per resort. The checked points and time windows do not establish that your whole route will be passable.
- Set SKIPLAN_NWS_USER_AGENT if you want to provide a contact string to NWS.

## Calendar outlook

`make` generates [CALENDAR-OUTLOOK.md](CALENDAR-OUTLOOK.md) with one column for each of the next three ski weekends and a one-way drive estimate for each resort. Each weekend cell shows Saturday’s forecast or three-season projection and a dated Airbnb search. 🎲 Feeling lucky, pal? flags a thin start based on a recent report. Searches are normally Friday–Sunday and use the configured guest count.

Below each resort name, the outlook shows the reported base depth, surface conditions, open terrain, and a link to the dated snow report when available. It labels missing values and undated reports.

The `.ics` file contains a tentative ski day when one qualifies. Otherwise it holds the Airbnb planning dates from check-in through the final night, with the ski recommendation, drive times and search links. Both events are marked free. In Google Calendar on a computer, use **Settings → Import & export** to import `SKI-EVENT.ics` when you decide to add the event. On macOS, open the `.ics` file or use `python3 scripts/calendar_note.py` to preview a qualifying ski day. [Google Calendar import help](https://support.google.com/calendar/answer/37118) · [EventKit notes](https://developer.apple.com/documentation/eventkit/ekcalendaritem/notes)

The event’s optional SkiPlan chat link opens the local project in the Mac desktop app. [Codex deep-link documentation](https://learn.chatgpt.com/docs/app/commands#deep-links)

## Publish the calendar outlook to Google Docs

When `.build/google-outlook.json` contains the native `document_id`, `make` publishes after writing the local reports. If the configuration also contains a `folder_id`, SkiPlan verifies the document in that Drive folder before editing. Playwright opens the configured Google Doc in Chrome and replaces its contents with an editable outlook table, clickable Airbnb links, and the report's generation timestamp in Eastern time. The report lists the weather evidence date separately. Use the local report as the source for edits.

Install Google Chrome in `/Applications` and run `make tokens` to verify the `google_login` in `resorts.yaml`. If you need to sign in, SkiPlan opens a regular Chrome window with its dedicated profile. Use the configured account, which needs edit access to the target Doc. When My Drive opens, quit the SkiPlan Chrome instance with **Command-Q**. Playwright then verifies the account and uses that profile for publishing. [Google's supported browser guidance](https://support.google.com/accounts/answer/7675428)

`make tokens` shows the earliest expiration Chrome reports for the Google sign-in cookies. Google can ask you to sign in sooner. If the last recorded cookie expiration has passed, SkiPlan reports when it expired before opening Chrome.

```sh
make requirements
make tokens
.venv/bin/python scripts/publish_outlook.py --publish
```

The Google Doc rotates its cover by the report date in Eastern time. It uses MLK and Presidents’ Day artwork on the respective Friday–Monday weekends, Valentine’s artwork on February 14, and St. Patrick’s and pond-skimming artwork in March and April. The report ends with links to more ski areas. Mont Tremblant appears in the regional comparison. Steamboat uses Colorado ski hours and appears as a destination watch.

## Schedule a daily refresh on macOS

Run `make install-daily-refresh` to install a user cron job for 7 p.m. every day, Mac local time. A run is skipped if the Mac is off or asleep at 7 p.m. Rerunning the installer keeps one SkiPlan entry and preserves your other cron jobs. It writes cron output to `.build/daily-refresh.log`. The scheduled run generates the local reports and publishes to the configured Google Doc when the saved Google session is active. If publishing reports a sign-in problem, run `make tokens` again.

