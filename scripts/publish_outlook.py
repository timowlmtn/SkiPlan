"""Package the generated calendar outlook and update its native Google Doc."""
import argparse
import json
import logging
from pathlib import Path
import re
import struct
import subprocess
import tempfile
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4
from xml.sax.saxutils import escape, quoteattr
from zipfile import ZIP_DEFLATED, ZipFile

from calendar_outlook import MARKDOWN_NAME, SVG_NAME

LOG = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]
CONFIG_NAME = "google-outlook.json"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
DOCS_MIME = "application/vnd.google-apps.document"
WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
OFFICE_RELS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
AIRBNB_LINK = re.compile(r"\[([^\]]+)\]\((https://www\.airbnb\.com/[^)]+)\)")
RASTERIZER = """
import AppKit
let input = URL(fileURLWithPath: CommandLine.arguments[1])
let output = URL(fileURLWithPath: CommandLine.arguments[2])
guard let image = NSImage(contentsOf: input),
      let bytes = image.tiffRepresentation,
      let bitmap = NSBitmapImageRep(data: bytes),
      let png = bitmap.representation(using: .png, properties: [:])
else { exit(1) }
try png.write(to: output)
"""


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


def outlook_png(svg_path, scratch):
    # AppKit draws SVG anchors without their nested text. Preserve those labels in the picture.
    svg = re.sub(r"</?a\b[^>]*>", "", svg_path.read_text(encoding="utf-8"))
    image_source = scratch / "outlook.svg"
    image_file = scratch / "outlook.png"
    image_source.write_text(svg, encoding="utf-8")
    module_cache = svg_path.parent / ".build" / "swift-cache"
    module_cache.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["swift", "-module-cache-path", str(module_cache), "-e", RASTERIZER, str(image_source), str(image_file)],
        capture_output=True, check=True, timeout=90,
    )
    return image_file.read_bytes()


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


def preview_xml(png):
    pixel_width, pixel_height = struct.unpack(">II", png[16:24])
    width = min(8250000, 6860000 * pixel_width // pixel_height)
    height = width * pixel_height // pixel_width
    return f"""
    <w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r><w:drawing>
      <wp:inline><wp:extent cx="{width}" cy="{height}"/>
        <wp:docPr id="1" name="Ski outlook illustration" descr="Illustrated calendar outlook; editable table follows."/>
        <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">
          <pic:pic><pic:nvPicPr><pic:cNvPr id="1" name="outlook.png"/><pic:cNvPicPr/></pic:nvPicPr>
            <pic:blipFill><a:blip r:embed="image"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>
            <pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{width}" cy="{height}"/></a:xfrm>
              <a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>
          </pic:pic>
        </a:graphicData></a:graphic>
      </wp:inline>
    </w:drawing></w:r></w:p>
    """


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
    with tempfile.TemporaryDirectory(prefix="skiplan-card-") as directory:
        png = outlook_png(report_dir / SVG_NAME, Path(directory))
    relationships = [f'<Relationship Id="image" Type="{OFFICE_RELS}/image" Target="media/outlook.png"/>']
    table = table_xml(rows, relationships)
    document = f"""<w:document xmlns:w="{WORD}" xmlns:r="{OFFICE_RELS}"
        xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
        xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
        xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">
        <w:body>{preview_xml(png)}
          <w:p><w:r><w:br w:type="page"/></w:r></w:p>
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
                         '<Default Extension="png" ContentType="image/png"/>'
                         '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                         'wordprocessingml.document.main+xml"/></Types>')
        archive.writestr("_rels/.rels", f'<Relationships xmlns="{PACKAGE_RELS}">'
                         f'<Relationship Id="document" Type="{OFFICE_RELS}/officeDocument" Target="word/document.xml"/>'
                         "</Relationships>")
        archive.writestr("word/document.xml", document)
        archive.writestr("word/_rels/document.xml.rels", f'<Relationships xmlns="{PACKAGE_RELS}">'
                         f'{"".join(relationships)}</Relationships>')
        archive.writestr("word/media/outlook.png", png)


def google_token():
    token = subprocess.run(
        ["gcloud", "auth", "application-default", "print-access-token", "--quiet"],
        capture_output=True, check=True, text=True, timeout=20,
    ).stdout.strip()
    if not token:
        raise ValueError("Google authorization returned no access token.")
    return token


def google_request(url, token, **kwargs):
    request = Request(url, **kwargs)
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def update_document(document_id, folder_id, token, docx):
    endpoint = f"https://www.googleapis.com/drive/v3/files/{document_id}"
    params = urlencode({"fields": "id,mimeType,parents", "supportsAllDrives": "true"})
    current = google_request(f"{endpoint}?{params}", token)
    if (current.get("id") != document_id or current.get("mimeType") != DOCS_MIME
            or folder_id not in current.get("parents", [])):
        raise ValueError("The configured Google Doc is no longer in the SkiPlan folder.")

    boundary = uuid4().hex
    metadata = json.dumps({"mimeType": DOCS_MIME}).encode()
    payload = (
        f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode()
        + metadata + f"\r\n--{boundary}\r\nContent-Type: {DOCX_MIME}\r\n\r\n".encode()
        + docx + f"\r\n--{boundary}--\r\n".encode()
    )
    params = urlencode({"uploadType": "multipart", "fields": "id,mimeType,webViewLink", "supportsAllDrives": "true"})
    result = google_request(f"https://www.googleapis.com/upload/drive/v3/files/{document_id}?{params}", token,
                            method="PATCH", data=payload,
                            headers={"Content-Type": f"multipart/related; boundary={boundary}"})
    if result.get("id") != document_id or result.get("mimeType") != DOCS_MIME:
        raise ValueError("Google did not confirm an in-place update of the native document.")
    return result.get("webViewLink")


def publish_if_configured(report_dir):
    config_path = report_dir / ".build" / CONFIG_NAME
    if not config_path.is_file():
        return False
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
        document_id, folder_id = config["document_id"], config["folder_id"]
        if not all(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]+", value)
                   for value in (document_id, folder_id)):
            raise ValueError("Invalid Google document or folder ID.")
        token = google_token()
        with tempfile.TemporaryDirectory(prefix="skiplan-docx-") as directory:
            docx = Path(directory) / "outlook.docx"
            make_docx(report_dir, docx)
            url = update_document(document_id, folder_id, token, docx.read_bytes())
    except HTTPError as exc:
        LOG.warning("Google Docs update failed (HTTP %s). Local outlook files were saved.", exc.code)
    except FileNotFoundError as exc:
        LOG.warning("Google Docs update needs %s. Local outlook files were saved.", exc.filename)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError):
        LOG.warning("Google Docs update failed. Check local Google authorization and the outlook files.")
    else:
        LOG.info("Published the refreshed calendar outlook%s", f" to {url}" if url else "")
        return True
    return False


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-dir", type=Path, default=ROOT)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--docx", type=Path, help="Write a Google Docs import file.")
    action.add_argument("--publish", action="store_true", help="Update the configured Google Doc.")
    args = parser.parse_args()
    if args.publish:
        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
        if not (args.report_dir / ".build" / CONFIG_NAME).is_file():
            parser.error(f"Configure .build/{CONFIG_NAME} first")
        raise SystemExit(0 if publish_if_configured(args.report_dir) else 1)
    make_docx(args.report_dir, args.docx)
