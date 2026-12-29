"""Install SkiPlan's daily refresh in the current user's crontab."""
import os
from pathlib import Path
import shlex
import subprocess

ROOT = Path(__file__).resolve().parents[1]
MARKER = "# SkiPlan daily refresh"
SCHEDULE = "0 19 * * *"
CRON_PATH = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"


def install():
    env = dict(os.environ, LC_ALL="C")
    current = subprocess.run(["crontab", "-l"], capture_output=True, text=True, env=env)
    if current.returncode and not (
        current.returncode == 1 and current.stderr.startswith("crontab: no crontab for ")
    ):
        raise RuntimeError(current.stderr.strip() or "Could not read the current crontab.")

    log_dir = ROOT / ".build"
    log_dir.mkdir(exist_ok=True)
    command = (
        f"cd {shlex.quote(str(ROOT))} && PATH={CRON_PATH} make ski-plan "
        f">> {shlex.quote(str(log_dir / 'daily-refresh.log'))} 2>&1"
    ).replace("%", r"\%")
    job = f"{SCHEDULE} {command} {MARKER}"
    lines = [line for line in current.stdout.splitlines() if not line.endswith(f" {MARKER}")]
    updated = "\n".join([*lines, job]) + "\n"
    if updated != current.stdout:
        subprocess.run(["crontab", "-"], input=updated, text=True, check=True)
    print("SkiPlan is scheduled for 7 p.m. every day, local time.")


if __name__ == "__main__":
    try:
        install()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        raise SystemExit(str(exc)) from None
