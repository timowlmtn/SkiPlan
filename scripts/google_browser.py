"""Use the Google Drive and Docs browser UI with a dedicated Chrome profile."""
from contextlib import contextmanager
import datetime as dt
import logging
from pathlib import Path
import subprocess
import time

LOG = logging.getLogger(__name__)
DOCS_ORIGIN = "https://docs.google.com"
EDITOR = ".kix-appview-editor"
SESSION_WINDOW = dt.timedelta(days=3)
CHROME_EXECUTABLE = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


class BrowserPublishError(Exception):
    pass


class GoogleSignInRequired(BrowserPublishError):
    pass


def chrome_profile():
    return Path.home() / ".config" / "skiplan" / "chrome"


def document_url(document_id):
    return f"{DOCS_ORIGIN}/document/d/{document_id}/edit"


@contextmanager
def chrome(debug_address=None):
    try:
        from selenium import webdriver
        from selenium.common.exceptions import WebDriverException
    except ImportError:
        raise BrowserPublishError("Run make requirements to install Selenium.") from None

    options = webdriver.ChromeOptions()
    if debug_address:
        options.debugger_address = debug_address
    else:
        options.add_argument(f"--user-data-dir={chrome_profile()}")
        options.add_argument("--headless")
        options.add_argument("--lang=en-US")
        options.add_argument("--window-size=1440,1100")
    try:
        with webdriver.Chrome(options=options) as driver:
            driver.set_page_load_timeout(40)
            driver.set_script_timeout(10)
            yield driver
    except PermissionError:
        raise BrowserPublishError("Selenium could not start its local Chrome connection. Run the command from Mac Terminal.") from None
    except WebDriverException as exc:
        raise BrowserPublishError(
            f"Chrome could not complete the Google Docs operation ({type(exc).__name__}). "
            "Close the SkiPlan Chrome window if it is open, then try again."
        ) from None


def open_editor(driver, document_id, *, wait_for_sign_in=False):
    from selenium.webdriver.support.ui import WebDriverWait

    url = document_url(document_id)
    driver.get(url)

    def editor_ready(browser):
        if browser.current_url.startswith("https://accounts.google.com/"):
            if wait_for_sign_in:
                return False
            raise GoogleSignInRequired("Sign in with make browser-login.")
        if browser.current_url.split("?", 1)[0].split("#", 1)[0].rstrip("/") != url:
            return False
        for editor in browser.find_elements("css selector", EDITOR):
            if editor.is_displayed() and browser.find_elements(
                "css selector", '#docs-edit-menu:not([aria-disabled="true"])'
            ) and browser.find_elements("css selector", ".docs-texteventtarget-iframe"):
                return editor
        return False

    return WebDriverWait(driver, 300 if wait_for_sign_in else 25).until(editor_ready)


def log_session(action, confirmed):
    now = dt.datetime.now(dt.timezone.utc)
    deadline = confirmed + SESSION_WINDOW
    LOG.info(
        "Google browser session %s at %s. SkiPlan confirmation expires at %s (%s remaining).",
        action, now.isoformat(timespec="seconds"), deadline.isoformat(timespec="seconds"),
        dt.timedelta(seconds=max(0, int((deadline - now).total_seconds()))),
    )


def sign_in_in_chrome(profile, document_id):
    from selenium.common.exceptions import WebDriverException

    port_file = profile / "DevToolsActivePort"
    try:
        previous_port_file = port_file.stat().st_mtime_ns
    except FileNotFoundError:
        previous_port_file = None
    try:
        process = subprocess.Popen(
            [str(CHROME_EXECUTABLE), f"--user-data-dir={profile}", "--no-first-run",
             "--remote-debugging-address=127.0.0.1", "--remote-debugging-port=0", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except OSError:
        raise BrowserPublishError("Could not open Google Chrome on this Mac.") from None

    try:
        ready_by = time.monotonic() + 15
        debug_address = None
        while process.poll() is None and time.monotonic() < ready_by:
            try:
                if port_file.stat().st_mtime_ns != previous_port_file:
                    port = int(port_file.read_text(encoding="ascii").splitlines()[0])
                    if 0 < port <= 65535:
                        debug_address = f"127.0.0.1:{port}"
                        break
            except (FileNotFoundError, IndexError, ValueError):
                pass
            time.sleep(0.2)
        if debug_address is None:
            raise BrowserPublishError("Could not connect to the Chrome window opened by SkiPlan.")

        print("If Google prompts you, sign in to the SkiPlan Doc. SkiPlan closes this window when it is ready.", flush=True)
        with chrome(debug_address) as driver:
            try:
                open_editor(driver, document_id, wait_for_sign_in=True)
            finally:
                try:
                    driver.execute_cdp_cmd("Browser.close", {})
                except WebDriverException:
                    pass
    finally:
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def browser_login(document_id):
    profile = chrome_profile()
    profile.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (profile / "Local State").is_file():
        try:
            with chrome() as driver:
                open_editor(driver, document_id)
        except GoogleSignInRequired:
            sign_in_in_chrome(profile, document_id)
    else:
        try:
            import selenium
        except ImportError:
            raise BrowserPublishError("Run make requirements to install Selenium.") from None
        sign_in_in_chrome(profile, document_id)

    confirmed = dt.datetime.now(dt.timezone.utc)
    (profile / "skiplan-confirmed-at").write_text(confirmed.isoformat(), encoding="utf-8")
    log_session("confirmed", confirmed)


def confirmation_time():
    try:
        confirmed = dt.datetime.fromisoformat(
            (chrome_profile() / "skiplan-confirmed-at").read_text(encoding="utf-8")
        )
        if confirmed.tzinfo is None:
            raise ValueError
    except (OSError, ValueError):
        return None
    return confirmed


def browser_status():
    confirmed = confirmation_time()
    if confirmed is None:
        print("No saved SkiPlan browser confirmation. Run make browser-login.")
        return
    now = dt.datetime.now(dt.timezone.utc)
    deadline = confirmed + SESSION_WINDOW
    print(f"Last browser confirmation: {confirmed.astimezone().isoformat(timespec='seconds')}")
    print(f"SkiPlan confirmation expires: {deadline.astimezone().isoformat(timespec='seconds')}")
    if confirmed <= now < deadline:
        print(f"Time remaining: {dt.timedelta(seconds=int((deadline - now).total_seconds()))}")
    else:
        print("SkiPlan browser confirmation has expired. Run make browser-login.")
    print("Google manages its own browser session expiration.")


def check_session():
    confirmed = confirmation_time()
    if confirmed is None:
        raise BrowserPublishError("Run make browser-login to set up the SkiPlan Chrome session.")
    now = dt.datetime.now(dt.timezone.utc)
    if not confirmed <= now < confirmed + SESSION_WINDOW:
        raise BrowserPublishError("Run make browser-login to reconfirm the SkiPlan Chrome session.")
    log_session("reused", confirmed)


def replace_document(document_id, folder_id, html, plain_text, expected_links):
    check_session()
    with chrome() as driver:
        from selenium.webdriver.common.action_chains import ActionChains
        from selenium.webdriver.common.keys import Keys
        from selenium.webdriver.support.ui import WebDriverWait

        if folder_id:
            driver.get(f"https://drive.google.com/drive/folders/{folder_id}")

            def document_in_folder(browser):
                if browser.current_url.startswith("https://accounts.google.com/"):
                    raise BrowserPublishError("Sign in with make browser-login.")
                return browser.find_elements("css selector", f'[data-id="{document_id}"]')

            WebDriverWait(driver, 25).until(document_in_folder)

        editor = open_editor(driver, document_id)
        driver.execute_cdp_cmd("Browser.grantPermissions", {
            "origin": DOCS_ORIGIN, "permissions": ["clipboardReadWrite", "clipboardSanitizedWrite"],
        })
        staged = driver.execute_async_script("""
            const [html, text, done] = arguments;
            navigator.clipboard.write([new ClipboardItem({
                "text/html": new Blob([html], {type: "text/html"}),
                "text/plain": new Blob([text], {type: "text/plain"})
            })]).then(() => done(true), () => done(false));
        """, html, plain_text)
        if not staged:
            raise BrowserPublishError("Chrome could not stage the formatted outlook. The Doc was not edited.")

        modifier = Keys.COMMAND if "Mac" in driver.execute_script("return navigator.platform") else Keys.CONTROL
        ActionChains(driver).click(editor).key_down(modifier).send_keys("aav").key_up(modifier).perform()

        def verify_copy(browser):
            if not browser.execute_async_script("""
                const done = arguments[0];
                navigator.clipboard.writeText("").then(() => done(true), () => done(false));
            """):
                return False
            ActionChains(browser).key_down(modifier).send_keys("aac").key_up(modifier).perform()
            return browser.execute_async_script(r"""
                const [lines, requiredLinks, done] = arguments;
                const normalize = value => value.replace(/\s+/g, " ").trim();
                navigator.clipboard.read().then(async items => {
                    for (const item of items) {
                        if (!item.types.includes("text/html") || !item.types.includes("text/plain")) continue;
                        const text = normalize(await (await item.getType("text/plain")).text());
                        const markup = await (await item.getType("text/html")).text();
                        const doc = new DOMParser().parseFromString(markup, "text/html");
                        const links = new Set(Array.from(doc.querySelectorAll("table a[href]"), anchor => {
                            const url = new URL(anchor.href);
                            return url.hostname === "www.google.com" && url.pathname === "/url"
                                ? url.searchParams.get("q") : anchor.href;
                        }));
                        return doc.querySelectorAll("table").length === 1
                            && lines.every(line => text.includes(normalize(line)))
                            && requiredLinks.every(link => links.has(link));
                    }
                    return false;
                }).then(done, () => done(false));
            """, plain_text.splitlines(), expected_links)

        WebDriverWait(driver, 15).until(verify_copy)
        driver.find_element("css selector", '[aria-label*="Document status"], #docs-save-indicator-badge').click()
        WebDriverWait(driver, 30).until(
            lambda browser: any(
                element.is_displayed() for element in browser.find_elements(
                    "xpath", "//*[not(*) and (contains(., 'Saved to Drive') or contains(., 'saved to Drive'))]"
                )
            )
        )
    return document_url(document_id)
