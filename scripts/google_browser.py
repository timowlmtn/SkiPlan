"""Publish the outlook through Google Docs using SkiPlan's Playwright session."""

from html.parser import HTMLParser
import re
import sys
from time import monotonic
from urllib.parse import parse_qs, urlsplit

from google_auth import DRIVE_ORIGIN, GoogleSessionError, browser_context, configured_login, require_google_session


DOCS_ORIGIN = "https://docs.google.com"

WRITE_CLIPBOARD = """
    async ([html, text]) => {
        await navigator.clipboard.write([new ClipboardItem({
            "text/html": new Blob([html], {type: "text/html"}),
            "text/plain": new Blob([text], {type: "text/plain"})
        })]);
    }
"""
READ_CLIPBOARD = """
    async () => {
        for (const item of await navigator.clipboard.read()) {
            if (!item.types.includes("text/html") || !item.types.includes("text/plain")) continue;
            return [await (await item.getType("text/plain")).text(),
                    await (await item.getType("text/html")).text()];
        }
        return null;
    }
"""


class BrowserPublishError(RuntimeError):
    pass


class ClipboardTable(HTMLParser):
    def __init__(self):
        super().__init__()
        self.count = 0
        self.image_count = 0
        self.links = set()

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.count += 1
        if tag == "img":
            self.image_count += 1
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                url = urlsplit(href)
                if url.hostname == "www.google.com" and url.path == "/url":
                    href = parse_qs(url.query).get("q", [href])[0]
                self.links.add(href)


def open_editor(page, document_id):
    url = f"{DOCS_ORIGIN}/document/d/{document_id}/edit"
    page.goto(f"{url}?authuser=0", wait_until="domcontentloaded")
    location = urlsplit(page.url)
    allowed_paths = {
        f"/document/d/{document_id}/edit",
        f"/document/u/0/d/{document_id}/edit",
    }
    if location.hostname != "docs.google.com" or location.path.rstrip("/") not in allowed_paths:
        raise BrowserPublishError("The configured Google Doc did not open for the verified Google account.")
    editor = page.locator(".kix-appview-editor:visible").first
    editor.wait_for(timeout=25_000)
    page.locator('#docs-edit-menu:not([aria-disabled="true"])').wait_for(timeout=25_000)
    page.locator(".docs-texteventtarget-iframe").wait_for(state="attached", timeout=25_000)
    return editor


def select_document(page):
    # Start outside the table so Select All targets the whole document body.
    page.keyboard.press("Meta+ArrowUp" if sys.platform == "darwin" else "Control+Home")
    page.keyboard.press("ControlOrMeta+a")


def verify_paste(page, plain_text, expected_links, expected_images):
    expected_words = plain_text.split()
    expected_links = set(expected_links)
    deadline = monotonic() + 15
    while monotonic() < deadline:
        page.evaluate('() => navigator.clipboard.writeText("")')
        select_document(page)
        page.keyboard.press("ControlOrMeta+c")
        clipboard = page.evaluate(READ_CLIPBOARD)
        if clipboard:
            text, html = clipboard
            table = ClipboardTable()
            table.feed(html)
            if (table.count == 1 and table.links == expected_links
                    and table.image_count == expected_images and text.split() == expected_words):
                return
        page.wait_for_timeout(250)
    raise BrowserPublishError("The saved Google Doc could not be verified against the complete calendar outlook.")


def replace_document(document_id, folder_id, html, plain_text, expected_links):
    try:
        login = configured_login()
        with browser_context() as context:
            page = require_google_session(context, login)
            if folder_id:
                page.goto(f"{DRIVE_ORIGIN}/drive/u/0/folders/{folder_id}", wait_until="domcontentloaded")
                page.locator(f'[data-id="{document_id}"]').first.wait_for(state="attached", timeout=25_000)

            editor = open_editor(page, document_id)
            context.grant_permissions(["clipboard-read", "clipboard-write"], origin=DOCS_ORIGIN)
            page.evaluate(WRITE_CLIPBOARD, [html, plain_text])
            editor.click()
            select_document(page)
            # Replace from a blank paragraph so Docs cannot inherit the previous footer link style.
            page.keyboard.press("Backspace")
            page.keyboard.press("ControlOrMeta+\\")
            page.keyboard.press("ControlOrMeta+v")

            page.locator('[aria-label*="Document status"], #docs-save-indicator-badge').first.click()
            page.get_by_text(re.compile(r"saved to Drive", re.IGNORECASE)).first.wait_for(timeout=30_000)
            editor = open_editor(page, document_id)
            editor.click()
            verify_paste(page, plain_text, expected_links, html.count("<img "))
    except GoogleSessionError as exc:
        raise BrowserPublishError(str(exc)) from exc
    return f"{DOCS_ORIGIN}/document/d/{document_id}/edit"
