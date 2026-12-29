"""Local, bounded preview only. Uploaded bytes never go to the model."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from connectors.whatsapp.sheets import MAX_BYTES, _cell, _rows

MAX_PASSAGES = 50


def _pdf(data, *, layout=False):
    binary = shutil.which("pdftotext")
    if not binary:
        raise ValueError("PDF extraction is unavailable here. Export as UTF-8 text or CSV.")
    if not data.startswith(b"%PDF-"):
        raise ValueError("This PDF is unreadable.")
    with tempfile.TemporaryDirectory() as directory:
        target = Path(directory, "out.txt")
        Path(directory, "input.pdf").write_bytes(data)
        try:
            result = subprocess.run(
                [binary, *(["-layout"] if layout else []), "-enc", "UTF-8", "-f", "1", "-l", "51", "input.pdf", "out.txt"],
                cwd=directory, timeout=8, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError("Could not extract the PDF. Try a smaller text file.") from exc
        if result.returncode or not target.exists() or target.stat().st_size > MAX_BYTES:
            raise ValueError("Use an unlocked, readable PDF with under 5 MB of text.")
        pages = target.read_text(encoding="utf-8").rstrip("\f").split("\f")
        if len(pages) > 50:
            raise ValueError("Split the PDF into files of at most 50 pages.")
        return pages


def _passages(pages):
    for page, text in enumerate(pages, 1):
        if "\x00" in text:
            raise ValueError("Use plain UTF-8 text.")
        for block, paragraph in enumerate(re.split(r"\n\s*\n", text.replace("\r\n", "\n")), 1):
            content = " ".join(paragraph.split())
            if not content:
                continue
            # Keep conditions and disclaimers with their paragraph. Never truncate an answer.
            question, sep, tail = content.partition("?")
            if sep and tail.strip() and len(question) <= 239:
                yield question + "?", tail.strip(), f"Page {page}, block {block}"
            else:
                title = content.split(". ")[0]
                yield title[:200], content, f"Page {page}, block {block}"


def _sheet(data, suffix):
    rows = iter(_rows(data, suffix))
    headers = [_cell(x).casefold() for x in next(rows, [])]
    if sorted(headers) != ["answer", "question"]:
        raise ValueError("Use just two columns named question and answer on the first sheet.")
    for line, row in enumerate(rows, 2):
        cells = [_cell(x) for x in row]
        if not any(cells):
            continue
        if len(cells) != 2 or not all(cells):
            raise ValueError(f"Add a question and an answer on row {line}.")
        yield cells[headers.index("question")], cells[headers.index("answer")], f"Row {line}"


def preview(data: bytes, filename: str):
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Choose a non-empty file up to 5 MB.")
    suffix = Path(filename).suffix.lower()
    try:
        if suffix in (".csv", ".xlsx", ".xls"):
            rows = _sheet(data, suffix)
        elif suffix in (".pdf", ".txt", ".md"):
            rows = _passages(_pdf(data) if suffix == ".pdf" else [data.decode("utf-8-sig")])
        else:
            raise ValueError("Choose PDF, TXT, MD, CSV, XLS or XLSX.")
        result = []
        for question, answer, locator in rows:
            if len(result) >= MAX_PASSAGES:
                raise ValueError(f"Split the file into groups of up to {MAX_PASSAGES} answers.")
            if len(question) > 240 or len(answer) > 800:
                raise ValueError(f"{locator} is too long. Use up to 240 characters per question and 800 per answer.")
            result.append(dict(question=question, answer=answer, locator=locator))
        if not result:
            raise ValueError("No text found. For a scan, export searchable text first.")
        return result
    except UnicodeError as exc:
        raise ValueError("Save the file as UTF-8 and try again.") from exc
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("This file could not be read. Check its format or export it as CSV.") from exc
