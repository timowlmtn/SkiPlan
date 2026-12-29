"""Verify the configured Google session in SkiPlan's persistent Playwright profile."""

from contextlib import contextmanager
from datetime import datetime
import fcntl
import json
from pathlib import Path
import subprocess
from time import time
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / ".build" / "playwright" / "google-chrome"
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
DRIVE_ORIGIN = "https://drive.google.com"
DRIVE_URL = f"{DRIVE_ORIGIN}/drive/u/0/my-drive"
SESSION_STATUS = "skiplan-session.json"
SIGN_IN_COOKIES = {"SID", "__Secure-1PSID", "__Secure-3PSID"}
ACCOUNT_MATCHES = r"""
    login => {
        if (location.origin !== "https://drive.google.com"
            || !/^\/drive\/(?:u\/0\/)?my-drive\/?$/.test(location.pathname)) return false;
        for (const control of document.querySelectorAll('[aria-label^="Google Account"]')) {
            if (control.getClientRects().length === 0) continue;
            const email = control.getAttribute("aria-label").match(/\(([^()\s]+@[^()\s]+)\)\s*$/);
            if (email && email[1].toLowerCase() === login) return true;
        }
        return false;
    }
"""


class GoogleSessionError(RuntimeError):
    pass


def configured_login():
    try:
        import yaml

        config = yaml.safe_load((ROOT / "resorts.yaml").read_text(encoding="utf-8"))
    except ImportError:
        raise GoogleSessionError("Run make requirements to install SkiPlan's dependencies.") from None
    except (OSError, yaml.YAMLError):
        raise GoogleSessionError("Could not read the Google login from resorts.yaml.") from None
    login = config.get("google_login") if isinstance(config, dict) else None
    if not isinstance(login, str) or "@" not in login:
        raise GoogleSessionError("Set google_login to your Google email address in resorts.yaml.")
    return login.strip().lower()


@contextmanager
def profile_lock():
    PROFILE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with PROFILE.with_suffix(".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise GoogleSessionError("Another SkiPlan process is using the Google profile. Try again when it finishes.") from None
        yield


@contextmanager
def browser_context():
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        raise GoogleSessionError("Run make requirements to install Playwright.") from None

    with profile_lock():
        try:
            with sync_playwright() as playwright:
                context = playwright.chromium.launch_persistent_context(
                    str(PROFILE), channel="chrome", headless=True, locale="en-US",
                    # Regular Chrome uses the macOS Keychain for this profile's cookies.
                    ignore_default_args=["--use-mock-keychain", "--password-store=basic"],
                    viewport={"width": 1440, "height": 1100},
                )
                try:
                    yield context
                finally:
                    context.close()
        except Error as exc:
            if not CHROME.is_file():
                raise GoogleSessionError("Install Google Chrome in /Applications to use SkiPlan's Google session.") from None
            if "SingletonLock" in str(exc) or "profile is in use" in str(exc):
                raise GoogleSessionError("Quit the Chrome instance opened by SkiPlan, then try again.") from None
            raise GoogleSessionError(
                "Playwright could not complete the Google operation in Chrome. Check the connection and try again."
            ) from exc


def open_drive(context):
    page = context.pages[0] if context.pages else context.new_page()
    page.goto(DRIVE_URL, wait_until="domcontentloaded")
    return page


def account_matches(page, login, *, timeout):
    from playwright.sync_api import TimeoutError

    try:
        page.wait_for_function(ACCOUNT_MATCHES, arg=login, timeout=timeout, polling=250)
    except TimeoutError:
        return False
    return True


def has_google_session(page, login):
    # Google redirects a signed-out visit to its sign-in site.
    return urlsplit(page.url).hostname != "accounts.google.com" and account_matches(
        page, login, timeout=15_000,
    )


def require_google_session(context, login):
    page = open_drive(context)
    if urlsplit(page.url).hostname == "accounts.google.com":
        raise GoogleSessionError(f"The SkiPlan profile is signed out of Google Drive. Run make tokens to sign in as {login}.")
    if not has_google_session(page, login):
        raise GoogleSessionError(f"Drive opened, but SkiPlan could not verify {login}. Check the account shown in Drive.")
    return page


def format_expiration(expires):
    return datetime.fromtimestamp(expires).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")


def report_session(context, login, action):
    expires = min((
        cookie["expires"] for cookie in context.cookies([DRIVE_URL])
        if cookie["name"] in SIGN_IN_COOKIES and cookie["expires"] > 0
    ), default=None)
    (PROFILE / SESSION_STATUS).write_text(
        json.dumps({"login": login, "expires": expires}), encoding="utf-8",
    )
    print(f"Google Drive session {action} for {login}.")
    if expires is None:
        print("Chrome reports no fixed expiration for the Google sign-in cookies.")
    else:
        print(f"Earliest Google sign-in cookie expiration: {format_expiration(expires)}.")


def report_renewal(login):
    try:
        status = json.loads((PROFILE / SESSION_STATUS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        status = None
    if not isinstance(status, dict) or status.get("login") != login:
        print(f"SkiPlan has no verified Google session for {login}.", flush=True)
        return

    expires = status.get("expires")
    if isinstance(expires, (int, float)) and 0 < expires <= time():
        print(f"The saved Google sign-in cookie expired at {format_expiration(expires)}. Opening Chrome to sign in again.", flush=True)
    else:
        print("The saved Google session is signed out or expired. Opening Chrome to sign in again.", flush=True)


def sign_in_in_chrome(login):
    with profile_lock():
        if not CHROME.is_file():
            raise GoogleSessionError("Install Google Chrome in /Applications to sign in to Google Drive.")
        print(f"Sign in to Google Drive as {login} in the SkiPlan Chrome window.", flush=True)
        print("When My Drive opens, quit that Chrome instance with Command-Q so SkiPlan can verify the session.", flush=True)
        result = subprocess.run(
            [str(CHROME), f"--user-data-dir={PROFILE}", "--no-first-run", "--no-default-browser-check",
             "--disable-extensions", "--disable-sync", "--new-window", DRIVE_URL],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        )
        if result.returncode:
            raise GoogleSessionError("The SkiPlan Chrome instance exited before sign-in could be verified.")


def ensure_google_session(login):
    if (PROFILE / "Local State").is_file():
        with browser_context() as context:
            page = open_drive(context)
            if has_google_session(page, login):
                report_session(context, login, "reused")
                return
            if urlsplit(page.url).hostname == "accounts.google.com":
                report_renewal(login)
            else:
                print(f"SkiPlan could not verify {login} in Drive. Opening Chrome to check the account.", flush=True)

    sign_in_in_chrome(login)
    with browser_context() as context:
        require_google_session(context, login)
        report_session(context, login, "verified")


def main():
    try:
        login = configured_login()
        ensure_google_session(login)
    except (GoogleSessionError, OSError) as exc:
        raise SystemExit(str(exc)) from None


if __name__ == "__main__":
    main()
