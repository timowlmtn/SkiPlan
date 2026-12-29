"""Package the generated calendar outlook and update its native Google Doc."""
import argparse
import json
import logging
from pathlib import Path
import re
from xml.sax.saxutils import escape, quoteattr
from zipfile import ZIP_DEFLATED, ZipFile

from calendar_outlook import MARKDOWN_NAME
from google_browser import BrowserPublishError, browser_login, browser_status, replace_document

LOG = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]
CONFIG_NAME = "google-outlook.json"
WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
OFFICE_RELS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
AIRBNB_LINK = re.compile(r"\[([^\]]+)\]\((https://www\.airbnb\.com/[^)]+)\)")


def read_calendar_report(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    title = lines[0].removeprefix("# ") if lines else ""
    rows = [
        [part.strip().replace(r"\|", "|") for part in re.split(r"(?<!\\)\|", line[1:-1])]
        for line in lines if line.startswith("|") and line.endswith("|")
    ]
    if not title or len(rows) < 3 or any(len(row) != 5 for row in rows):
        raise ValueError("The calendar outlook does not contain a five-column table.")
    table_start = next(index for index, line in enumerate(lines) if line.startswith("|"))
    heading = [line for line in lines[1:table_start] if line]
    return title, heading, [rows[0], *rows[2:]]


def paragraph(content, size=20, *, strong=False, color="172F40", link=None):
    properties = f'<w:color w:val="{color}"/><w:sz w:val="{size}"/>'
    if strong:
        properties += "<w:b/>"
    if link:
        properties += '<w:u w:val="single"/>'
    run = f'<w:r><w:rPr>{properties}</w:rPr><w:t xml:space="preserve">{escape(content)}</w:t></w:r>'
    if link:
        run = f'<w:hyperlink r:id="{link}">{run}</w:hyperlink>'
    return f'<w:p><w:pPr><w:spacing w:after="65"/></w:pPr>{run}</w:p>'


def table_xml(rows, relationships):
    widths = (1500, 1350, 3670, 3670, 3670)
    grid = "".join(f'<w:gridCol w:w="{width}"/>' for width in widths)
    table = [f'<w:tbl><w:tblPr><w:tblW w:w="{sum(widths)}" w:type="dxa"/>'
             '<w:tblLayout w:type="fixed"/></w:tblPr>', f"<w:tblGrid>{grid}</w:tblGrid>"]
    for index, row in enumerate(rows):
        heading = index == 0
        fill = "153748" if heading else ("F1F8F9" if index % 2 else "FFFFFF")
        table.append("<w:tr><w:trPr><w:cantSplit/>" + ("<w:tblHeader/>" if heading else "") + "</w:trPr>")
        for cell_index, (cell, width) in enumerate(zip(row, widths)):
            table.append(f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>'
                         f'<w:shd w:fill="{fill}"/></w:tcPr>')
            for part in cell.split("<br>"):
                match = AIRBNB_LINK.fullmatch(part)
                if match:
                    link_id = f"link{len(relationships)}"
                    relationships.append(
                        f'<Relationship Id="{link_id}" Type="{OFFICE_RELS}/hyperlink" '
                        f'Target={quoteattr(match[2])} TargetMode="External"/>'
                    )
                    table.append(paragraph(match[1], 18, color="095F60", link=link_id))
                else:
                    table.append(paragraph(part, 18, strong=heading or cell_index == 0,
                                           color="FFFFFF" if heading else "172F40"))
            table.append("</w:tc>")
        table.append("</w:tr>")
    return "".join([*table, "</w:tbl>"])


def make_docx(report_dir, destination):
    title, heading, rows = read_calendar_report(report_dir / MARKDOWN_NAME)
    relationships = []
    table = table_xml(rows, relationships)
    document = f"""<w:document xmlns:w="{WORD}" xmlns:r="{OFFICE_RELS}">
        <w:body>
          {paragraph(title, 36, strong=True)}
          {''.join(paragraph(line) for line in heading)}
          {table}
          <w:sectPr><w:pgSz w:w="15840" w:h="12240" w:orient="landscape"/>
            <w:pgMar w:top="810" w:right="900" w:bottom="810" w:left="900"/>
          </w:sectPr>
        </w:body></w:document>"""
    with ZipFile(destination, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml",
                         '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                         '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                         'wordprocessingml.document.main+xml"/></Types>')
        archive.writestr("_rels/.rels", f'<Relationships xmlns="{PACKAGE_RELS}">'
                         f'<Relationship Id="document" Type="{OFFICE_RELS}/officeDocument" Target="word/document.xml"/>'
                         "</Relationships>")
        archive.writestr("word/document.xml", document)
        archive.writestr("word/_rels/document.xml.rels", f'<Relationships xmlns="{PACKAGE_RELS}">'
                         f'{"".join(relationships)}</Relationships>')


def browser_content(report_dir):
    title, heading, rows = read_calendar_report(report_dir / MARKDOWN_NAME)
    html = [f"<h1>{escape(title)}</h1>", *(f"<p>{escape(line)}</p>" for line in heading),
            '<table style="border-collapse: collapse">']
    text = [title, *heading]
    links = []
    for index, row in enumerate(rows):
        tag = "th" if index == 0 else "td"
        html.append("<tr>")
        for cell in row:
            parts = []
            for line in cell.split("<br>"):
                match = AIRBNB_LINK.fullmatch(line)
                if match:
                    label, url = match.groups()
                    links.append(url)
                    parts.append(f"<a href={quoteattr(url)}>{escape(label)}</a>")
                    text.append(label)
                else:
                    parts.append(escape(line))
                    text.append(line)
            html.append(
                f'<{tag} style="border: 1px solid #89959c; padding: 5px; vertical-align: top">'
                + "<br>".join(parts) + f"</{tag}>"
            )
        html.append("</tr>")
    html.append("</table>")
    return "".join(html), "\n".join(text), links


def read_publish_config(report_dir):
    config = json.loads((report_dir / ".build" / CONFIG_NAME).read_text(encoding="utf-8"))
    document_id, folder_id = config["document_id"], config.get("folder_id")
    if not isinstance(document_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", document_id):
        raise ValueError("Invalid Google document ID.")
    if folder_id is not None and (not isinstance(folder_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", folder_id)):
        raise ValueError("Invalid Google Drive folder ID.")
    return document_id, folder_id


def publish_if_configured(report_dir):
    if not (report_dir / ".build" / CONFIG_NAME).is_file():
        return False
    try:
        document_id, folder_id = read_publish_config(report_dir)
        html, text, links = browser_content(report_dir)
        url = replace_document(document_id, folder_id, html, text, links)
    except BrowserPublishError as exc:
        LOG.warning("Google Docs update could not be confirmed. %s Local outlook files were saved.", exc)
    except (ValueError, KeyError, OSError):
        LOG.warning("Google Docs update failed. Check the publishing configuration and local outlook files.")
    else:
        LOG.info("Published the refreshed calendar outlook to %s", url)
        return True
    return False


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-dir", type=Path, default=ROOT)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--docx", type=Path, help="Write a Google Docs import file.")
    action.add_argument("--publish", action="store_true", help="Update the configured Google Doc in Chrome.")
    action.add_argument("--browser-login", action="store_true", help="Sign in to Google in the SkiPlan Chrome profile.")
    action.add_argument("--browser-status", action="store_true", help="Show when the saved Chrome confirmation expires.")
    args = parser.parse_args()
    if args.browser_status:
        browser_status()
    elif args.publish or args.browser_login:
        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
        if not (args.report_dir / ".build" / CONFIG_NAME).is_file():
            parser.error(f"Configure .build/{CONFIG_NAME} first")
        if args.browser_login:
            try:
                logging.getLogger().addHandler(
                    logging.FileHandler(args.report_dir / ".build" / "planner.log", encoding="utf-8")
                )
                document_id, _ = read_publish_config(args.report_dir)
                browser_login(document_id)
            except (BrowserPublishError, ValueError, KeyError, OSError) as exc:
                parser.exit(1, f"Google browser login failed: {exc}\n")
        else:
            raise SystemExit(0 if publish_if_configured(args.report_dir) else 1)
    else:
        make_docx(args.report_dir, args.docx)
