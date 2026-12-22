"""Bounded spreadsheet import, safe interpolation and CSV export."""
import csv
import io
import math
import re
from pathlib import Path
from zipfile import ZipFile

from python_calamine import CalamineWorkbook

from .phones import e164

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 10_000
VARIABLE = re.compile(r"{{\s*([^{}]+?)\s*}}")
PHONE_FIELDS = ("phone", "phonenumber", "whatsapp", "whatsappnumber", "mobile", "mobilenumber",
                "contactnumber", "number", "tel", "telephone", "contact", "whatsappphone")


def _cell(value):
    if isinstance(value, float):
        if not math.isfinite(value):
            return ""
        if value.is_integer():
            return str(int(value))
    return str(value if value is not None else "").strip()


def _rows(data, suffix):
    if suffix == ".csv":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("Save the CSV as UTF-8 and upload it again.") from exc
        if "\x00" in text:
            raise ValueError("This file is not a UTF-8 CSV.")
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        yield from csv.reader(io.StringIO(text, newline=""), dialect, strict=True)
        return
    if suffix == ".xlsx":
        with ZipFile(io.BytesIO(data)) as archive:
            if len(archive.infolist()) > 2000 or sum(f.file_size for f in archive.infolist()) > 40*1024*1024:
                raise ValueError("Workbook is too large when unpacked. Export a smaller CSV.")
            if "xl/workbook.xml" not in archive.namelist():
                raise ValueError("Invalid Excel workbook.")
    elif suffix != ".xls" or not data.startswith(bytes.fromhex("D0CF11E0A1B11AE1")):
        raise ValueError("Select a valid .xlsx, .xls or .csv file.")
    with CalamineWorkbook.from_filelike(io.BytesIO(data)) as book:
        sheet = book.get_sheet_by_index(0)
        if sheet.height > MAX_ROWS + 1 or sheet.width > 50 or (sheet.end and sheet.end[0] > MAX_ROWS):
            raise ValueError("Use at most 10,000 contacts and 50 columns.")
        yield from sheet.iter_rows()


def parse(data: bytes, filename: str, phone_column: str = "", local_india: bool = False):
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Choose a non-empty file of 5 MB or less.")
    headers, records, seen = [], [], {}
    size = 0
    try:
        for line, raw in enumerate(_rows(data, Path(filename).suffix.lower()), 1):
            if len(raw) > 50 or line > MAX_ROWS + 1:
                raise ValueError("Use at most 10,000 contacts and 50 columns.")
            cells = [_cell(x) for x in raw]
            if not any(cells):
                continue
            size += sum(map(len, cells))
            if size > 8_000_000 or any(len(x) > 4096 for x in cells):
                raise ValueError("Sheet content is too large. Remove unused columns or long notes.")
            if not headers:
                headers = cells
                if any(not h or len(h) > 100 or re.search(r"[{}\r\n]", h) for h in headers) or (
                    len({h.casefold() for h in headers}) != len(headers)
                ):
                    raise ValueError("Use unique, non-empty column headers of up to 100 characters without braces.")
                keys = {re.sub(r"[\W_]", "", h.casefold()): h for h in headers}
                phone_column = phone_column or next((keys[k] for k in PHONE_FIELDS if k in keys), headers[0])
                if phone_column not in headers:
                    raise ValueError("Choose a phone column from this sheet.")
                continue
            if len(cells) > len(headers):
                raise ValueError(f"Row {line} has more values than headers.")
            fields = dict(zip(headers, cells + [""] * (len(headers) - len(cells))))
            try:
                phone = e164(fields[phone_column], indian_local=local_india)
                if phone in seen:
                    state, error = "duplicate", f"Same number as row {seen[phone]}."
                else:
                    seen[phone] = line
                    state, error = "valid", None
            except ValueError as exc:
                phone, state, error = None, "invalid", str(exc)
            records.append(dict(row_number=line, fields=fields, phone=phone, state=state, error=error))
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Cannot read this file. Check for corruption, encryption or invalid formatting.") from exc
    if not records:
        raise ValueError("Add a header row and at least one contact to the first sheet.")
    return headers, phone_column, records


def render(pattern, fields, template=False):
    values = []
    def replace(match):
        key = match.group(1).strip()
        if key not in fields:
            raise ValueError(f"Unknown column '{key[:100]}'. Use the exact header.")
        if not fields[key]:
            raise ValueError(f"Missing value for '{key}'.")
        values.append(fields[key])
        return fields[key]

    remainder = VARIABLE.sub("", pattern)
    if "{{" in remainder or "}}" in remainder:
        raise ValueError("Check the braces around each column name.")
    if template and remainder.strip(" \n\t,"):
        raise ValueError("Use only ordered {{column}} variables for approved templates.")
    if len(VARIABLE.findall(pattern)) > 40:
        raise ValueError("Use at most 40 variables.")
    text = VARIABLE.sub(replace, pattern).strip()
    if len(text) > 4096 or (not template and not text):
        raise ValueError("Personalized messages must be between 1 and 4,096 characters.")
    return text, values


def csv_line(values):
    # Prevent formula execution when the exported sheet is opened in Excel.
    stream = io.StringIO()
    csv.writer(stream).writerow(
        ("'" + v if v.lstrip().startswith(("=", "+", "-", "@")) or v.startswith(("\t", "\r", "\n")) else v)
        for v in (str(x if x is not None else "") for x in values)
    )
    return stream.getvalue()
