---
name: ski-calendar
description: Preview or add the tentative SkiPlan weekend note in the user's macOS Calendar and provide its link back to the SkiPlan Codex project.
---

Read the current OUTLOOK.md and SKI-EVENT.md. Use `python3 scripts/calendar_note.py` to see the qualifying date. For an authorized calendar write run `python3 scripts/calendar_note.py --apply`, optionally with `--calendar` and the user's exact calendar name. Refresh the evidence if the preview is stale. Report when no date qualifies or Calendar access is unavailable.

Use `python3 scripts/calendar_note.py --link` for the current project's calendar URL. The link opens a new local chat in SkiPlan with a prefilled prompt. The user sends it to start that conversation.
