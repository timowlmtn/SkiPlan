"""Package the generated calendar outlook and update its native Google Doc."""
import argparse
from datetime import date
import json
import logging
from pathlib import Path
import re
from xml.sax.saxutils import escape, quoteattr
from zipfile import ZIP_DEFLATED, ZipFile

from brochure import THEMES, cover_html, edition, illustrated_line
from calendar_outlook import EXPLORE_HEADING, MARKDOWN_NAME
from google_browser import BrowserPublishError, replace_document

LOG = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]
CONFIG_NAME = "google-outlook.json"
WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
OFFICE_RELS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
CELL_LINK = re.compile(r"\[([^\]]+)\]\((https://[^)]+)\)")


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
    widths = (2400, 1350, 3370, 3370, 3370)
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
            for line_index, part in enumerate(cell.split("<br>")):
                match = CELL_LINK.fullmatch(part)
                if match:
                    link_id = f"link{len(relationships)}"
                    relationships.append(
                        f'<Relationship Id="{link_id}" Type="{OFFICE_RELS}/hyperlink" '
                        f'Target={quoteattr(match[2])} TargetMode="External"/>'
                    )
                    table.append(paragraph(match[1], 18, color="095F60", link=link_id))
                else:
                    table.append(paragraph(part, 18, strong=heading or (cell_index == 0 and line_index == 0),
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
    report = report_dir / MARKDOWN_NAME
    title, heading, rows = read_calendar_report(report)
    generated = next((line for line in heading if line.startswith("Outlook generated ")), "")
    theme = edition(date.fromisoformat(generated.split()[2]) if generated else date.today())
    name, ink, tint = THEMES[theme]
    html = [
        f'<p align="center" style="text-align:center; margin:0">{cover_html(theme)}</p>',
        f'<p style="font: bold 10pt Arial; color:{ink}; margin:5pt 0">{escape(name.upper())}</p>',
        f'<h1 style="font: bold 31pt Georgia; color:{ink}; margin:0 0 6pt">{escape(title)}</h1>',
        *(f'<p style="font: 9pt Arial; color:#344451; margin:2pt 0">{escape(line)}</p>' for line in heading),
        '<table style="border-collapse:collapse; width:936px">',
    ]
    text = [name.upper(), title, *heading]
    links = []
    for index, row in enumerate(rows):
        tag = "th" if index == 0 else "td"
        html.append('<tr style="break-inside:avoid; page-break-inside:avoid">')
        for cell_index, cell in enumerate(row):
            parts = []
            for line_index, line in enumerate(cell.split("<br>")):
                match = CELL_LINK.fullmatch(line)
                if match:
                    label, url = match.groups()
                    links.append(url)
                    parts.append(f'<a style="color:{ink}" href={quoteattr(url)}>{escape(label)}</a>')
                    text.append(label)
                else:
                    styled, label = illustrated_line(line)
                    if index == 0:
                        styled = f'<strong style="color:#ffffff">{styled}</strong>'
                    elif cell_index == 0 and line_index == 0:
                        styled = f'<strong style="font: bold 12pt Georgia; color:{ink}">{styled}</strong>'
                    parts.append(styled)
                    text.append(label)
            fill = ink if index == 0 else tint if cell_index == 0 or index % 2 else "#ffffff"
            color = "#ffffff" if index == 0 else "#172f40"
            width = (192, 90, 218, 218, 218)[cell_index]
            html.append(
                f'<{tag} width="{width}" bgcolor="{fill}" style="width:{width}px; background-color:{fill}; '
                f'color:{color}; border:1px solid #c5d2da; padding:6px; vertical-align:top; font:9pt Arial">'
                + "<br>".join(parts) + f"</{tag}>"
            )
        html.append("</tr>")
    html.append("</table>")
    _, _, footer = report.read_text(encoding="utf-8").partition(f"\n## {EXPLORE_HEADING}\n")
    destinations = [match.groups() for line in footer.splitlines()
                    if line.startswith("- ") and (match := CELL_LINK.fullmatch(line[2:]))]
    if destinations:
        html.append(f'<h2 style="font: bold 18pt Georgia; color:{ink}">{escape(EXPLORE_HEADING)}</h2>')
        text.append(EXPLORE_HEADING)
        footer_links = []
        for label, url in destinations:
            footer_links.append(f'<a style="color:{ink}" href={quoteattr(url)}>{escape(label)}</a>')
            links.append(url)
        html.append('<p style="font: 9pt Arial">' + " &nbsp;·&nbsp; ".join(footer_links) + "</p>")
        text.append(" · ".join(label for label, _ in destinations))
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
        LOG.info("Google Docs publishing skipped. Set the destination in .build/%s.", CONFIG_NAME)
        return None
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
    action.add_argument("--publish", action="store_true", help="Update the configured Google Doc through Playwright.")
    args = parser.parse_args()
    if args.publish:
        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
        if not (args.report_dir / ".build" / CONFIG_NAME).is_file():
            parser.error(f"Configure .build/{CONFIG_NAME} first")
        raise SystemExit(0 if publish_if_configured(args.report_dir) else 1)
    else:
        make_docx(args.report_dir, args.docx)
