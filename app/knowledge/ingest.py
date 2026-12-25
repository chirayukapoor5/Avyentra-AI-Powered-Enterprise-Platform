from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePath
import re
from zipfile import ZipFile

from docx import Document
from pypdf import PdfReader


MAX_UPLOAD_BYTES = 5 * 1024 * 1024
FORMATS = {".txt", ".md", ".pdf", ".docx"}


class InvalidDocument(ValueError):
    pass


@dataclass(frozen=True)
class Passage:
    text: str
    section: str | None = None
    page: int | None = None


def extract(filename: str, raw: bytes) -> list[Passage]:
    suffix = PurePath(filename).suffix.lower()
    if suffix not in FORMATS:
        raise InvalidDocument("Upload a PDF, DOCX, Markdown or UTF-8 text file.")
    if not raw or len(raw) > MAX_UPLOAD_BYTES:
        raise InvalidDocument("The file must be between 1 byte and 5 MiB.")
    try:
        if suffix == ".pdf":
            reader = PdfReader(BytesIO(raw))
            if reader.is_encrypted or len(reader.pages) > 100:
                raise InvalidDocument("Use an unencrypted PDF with at most 100 pages.")
            passages = [
                Passage(page.extract_text() or "", page=number)
                for number, page in enumerate(reader.pages, start=1)
            ]
        elif suffix == ".docx":
            with ZipFile(BytesIO(raw)) as archive:
                if sum(member.file_size for member in archive.infolist()) > 20 * 1024 * 1024:
                    raise InvalidDocument("The unpacked DOCX exceeds 20 MiB.")
            passages = []
            section = None
            for paragraph in Document(BytesIO(raw)).paragraphs:
                if paragraph.style.name.startswith("Heading"):
                    section = paragraph.text.strip()
                else:
                    passages.append(Passage(paragraph.text, section))
        else:
            text = raw.decode("utf-8-sig")
            passages = []
            section = None
            paragraphs: list[str] = []
            for line in text.splitlines():
                heading = re.fullmatch(r"#{1,6}\s+(.+)", line) if suffix == ".md" else None
                if heading:
                    passages.append(Passage("\n".join(paragraphs), section))
                    section = heading[1]
                    paragraphs = []
                else:
                    paragraphs.append(line)
            passages.append(Passage("\n".join(paragraphs), section))
    except InvalidDocument:
        raise
    except Exception as error:
        raise InvalidDocument("The document could not be decoded or parsed.") from error
    if sum(len(passage.text) for passage in passages) > 500_000:
        raise InvalidDocument("The extracted text exceeds 500,000 characters.")
    if not any(passage.text.strip() for passage in passages):
        raise InvalidDocument("No extractable text. Scanned documents need OCR before upload.")
    return passages


def chunk(passages: list[Passage], size: int = 105, overlap: int = 18) -> list[Passage]:
    if not 30 <= size <= 220 or not 0 <= overlap < size:
        raise ValueError("Chunk size must be 30–220 words with smaller nonnegative overlap.")
    result = []
    for passage in passages:
        words = passage.text.split()
        if not words:
            continue
        start = 0
        while start < len(words):
            end = min(start + size, len(words))
            if end < len(words):
                sentence_ends = [
                    index for index in range(start + max(size // 2, overlap + 1), end)
                    if words[index - 1].endswith((".", "!", "?"))
                ]
                if sentence_ends:
                    end = sentence_ends[-1]
            result.append(Passage(" ".join(words[start:end]), passage.section, passage.page))
            if end == len(words):
                break
            start = end - overlap
    return result
