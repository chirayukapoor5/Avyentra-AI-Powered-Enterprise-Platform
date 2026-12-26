"""Bounded layout extraction for the workspace PDF loader."""

from collections import Counter
from io import BytesIO
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

import pdfplumber
from pypdf import PdfReader

from app.knowledge.ingest import InvalidDocument, Passage

MAX_PAGES = 160
MAX_PAGE_GLYPHS = 25_000
SECTION = re.compile(r"^(?:(?:\d+(?:\.\d+)+|[A-Z]{2,3}-\d+)\.?\s+\S|(?:Chapter|Module|Appendix)\s+[0-9A-Z]\b)")


def ocr_page(page, executable):
    if not executable:
        return None
    with TemporaryDirectory() as directory:
        path = Path(directory) / "page.png"
        resolution = min(180, int(2500 * 72 / max(page.width, page.height)))
        if resolution < 72:
            return None
        page.to_image(resolution=resolution).save(path)
        result = subprocess.run(
            [executable, str(path), "stdout", "-l", "eng"],
            capture_output=True, timeout=20, check=True,
        )
        return result.stdout.decode("utf-8").strip()


def table_rows(table):
    rows = [[re.sub(r"\s+", " ", cell or "").strip() for cell in row] for row in table.extract()]
    if len(rows) < 2 or len(rows[0]) < 2:
        return []
    header = rows[0]
    return [
        " | ".join(f"{label}: {value}" if label else value for label, value in zip(header, row) if value)
        for row in rows[1:] if sum(bool(cell) for cell in row) >= 2
    ]


def columns(page):
    """Split only when the central gutter is empty across most of the body."""
    if page.width < 450 or len(page.chars) < 500:
        return [page]
    middle = page.width / 2
    bands = set()
    crossed = set()
    left = right = 0
    for char in page.chars:
        if not page.height * 0.13 <= char["top"] <= page.height * 0.88:
            continue
        band = int(char["top"] / 12)
        bands.add(band)
        if char["x0"] < middle + 9 and char["x1"] > middle - 9:
            crossed.add(band)
        left += char["x1"] <= middle - 9
        right += char["x0"] >= middle + 9
    if not bands or len(crossed) > 2 or min(left, right) < 0.30 * (left + right) or min(left, right) < 250:
        return [page]
    x0, top, x1, bottom = page.bbox
    return [page.crop((x0, top, middle, bottom)), page.crop((middle, top, x1, bottom))]


def extract_pdf(raw, diagnostics):
    reader = PdfReader(BytesIO(raw))
    if reader.is_encrypted or len(reader.pages) > MAX_PAGES:
        raise InvalidDocument(f"Use an unencrypted PDF with at most {MAX_PAGES} pages.")
    executable = os.getenv("AVYENTRA_TESSERACT")
    passages = []
    section = None
    ocr_attempts = 0
    with pdfplumber.open(BytesIO(raw)) as pdf:
        for original in pdf.pages:
            page = original
            number = page.page_number
            details = {"page": number, "status": "text", "table_rows": 0, "columns": 1}
            diagnostics.append(details)
            try:
                if len(page.chars) > MAX_PAGE_GLYPHS:
                    details["status"] = "page_limit"
                    continue
                page = page.dedupe_chars(tolerance=1)
                if len(page.chars) < 30 and page.images:
                    details["status"] = "needs_ocr"
                    if not executable or ocr_attempts >= 5:
                        continue
                    ocr_attempts += 1
                    try:
                        text = ocr_page(page, executable)
                    except (OSError, ValueError, subprocess.SubprocessError):
                        details["status"] = "ocr_failed"
                    else:
                        if text and len(text) >= 30:
                            passages.append(Passage(text, None, number))
                            details["status"] = "ocr_review"
                    continue

                tables = [(table, table_rows(table)) for table in page.find_tables()]
                recognized = [(table, rows) for table, rows in tables if rows]
                if not tables and re.search(r"(?m)^\s*Table\s+\d+\s*[:.]", page.extract_text() or ""):
                    inferred = page.find_tables({"vertical_strategy": "text", "horizontal_strategy": "lines"})
                    for table in inferred:
                        grid = table.extract()
                        if (
                            len(grid) >= 4 and len(grid[0]) >= 3
                            and all(cell and "\n" not in cell and len(cell) >= 3 for cell in grid[0])
                            and all(sum(bool(cell) for cell in row) == len(row) for row in grid[1:])
                        ):
                            recognized.append((table, table_rows(table)))
                    if not recognized:
                        details["table_review"] = True
                if tables and len(tables) != len(recognized):
                    details["table_review"] = True
                boxes = [table.bbox for table, _ in recognized]

                def outside_table(char):
                    x = (char["x0"] + char["x1"]) / 2
                    y = (char["top"] + char["bottom"]) / 2
                    return not any(x0 <= x < x1 and top <= y < bottom for x0, top, x1, bottom in boxes)

                body = page.filter(outside_table) if boxes else page
                regions = columns(body)
                details["columns"] = len(regions)
                text = "\n".join(region.extract_text() or "" for region in regions)
                if "\ufffd" in text or len(re.findall(r"\(cid:\d+\)", text)) > 2:
                    details["status"] = "suspect_encoding"
                    continue
                if not text.strip() and not recognized:
                    details["status"] = "blank"
                    continue
                sizes = Counter(round(char["size"]) for char in body.chars)
                normal_size = sizes.most_common(1)[0][0] if sizes else 0
                heading_lines = set()
                if normal_size:
                    words = body.extract_words(extra_attrs=["size"])
                    lines = {}
                    for word in words:
                        if word["size"] >= normal_size + 2:
                            lines.setdefault(round(word["top"] / 3), []).append(word["text"])
                    heading_lines = {" ".join(words) for words in lines.values()}
                lines = []
                for line in text.splitlines():
                    label = line.strip()
                    if 5 <= len(label) <= 100 and not label.endswith((".", "?", ":")) and (
                        SECTION.match(label) or label in heading_lines
                    ):
                        if lines:
                            passages.append(Passage("\n".join(lines), section, number))
                            lines = []
                        section = label
                    lines.append(line)
                if lines:
                    passages.append(Passage("\n".join(lines), section, number))
                for _, rows in recognized:
                    passages.extend(Passage(row, "Table", number) for row in rows)
                    details["table_rows"] += len(rows)
            finally:
                page.close()
                if original is not page:
                    original.close()
    return passages
