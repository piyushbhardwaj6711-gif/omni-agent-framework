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
MAX_UNZIPPED_BYTES = 25 * 1024 * 1024
MAX_ROWS = 10_000
_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "|", "＝", "＋", "－", "＠")
_CSV_DANGER_EMBEDDED_RE = re.compile(r"[\r\n][ \t]*[=+\-@|＝＋－＠]")
VARIABLE = re.compile(r"{{\s*([^{}]+?)\s*}}")
NAME_FIELDS = ("name", "fullname", "customername", "clientname", "contactname", "firstname")
PHONE_FIELDS = ("number", "contact", "phoneno", "mobileno", "whatsappno", "contactno", "phone", "phonenumber", "whatsapp", "whatsappnumber", "mobile", "mobilenumber",
                "contactnumber", "tel", "telephone", "whatsappphone")


def header_key(label):
    return re.sub(r"[\W_]", "", label.casefold())


def contact_name(fields):
    for alias in NAME_FIELDS:
        for key, value in fields.items():
            if header_key(key) == alias and value:
                return value.strip()
    return ""


def classify(fields, column, local_india, seen, line):
    if not column:
        return None, "invalid", "Choose the column containing WhatsApp numbers."
    try:
        phone = e164(fields[column], indian_local=local_india)
    except ValueError as exc:
        return None, "invalid", str(exc)
    if phone in seen:
        return phone, "duplicate", f"Same number as row {seen[phone]}."
    seen[phone] = line
    return phone, "valid", None


def _cell(value):
    if isinstance(value, float):
        if not math.isfinite(value):
            return ""
        if value.is_integer():
            return str(int(value))
    return str(value if value is not None else "").strip()


def _text_contacts(data, suffix):
    if suffix == ".pdf":
        from application.knowledge_files import _pdf
        text = "\n".join(_pdf(data, layout=True))
    else:
        text = data.decode("utf-8-sig")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines or "\x00" in text:
        raise ValueError("Use a text-based contact list. Scanned PDFs need a CSV export.")
    if all(re.fullmatch(r"\+?\d[\d ()-]{6,46}\d", line) for line in lines):
        yield ["phone"]
        yield from ([line] for line in lines)
        return
    delimiter = next((sep for sep in ("\t", ",", ";", "|") if sep in lines[0]), None)
    def split(line):
        if delimiter:
            return [s.strip() for s in next(csv.reader([line], delimiter=delimiter, strict=True))]
        return re.split(r"\s{2,}", line)
    headers = split(lines[0])
    if not any(re.sub(r"[\W_]", "", h.casefold()) in PHONE_FIELDS for h in headers):
        raise ValueError("Use a table with a phone header or one international number per line. No contacts were added.")
    yield headers
    for line in lines[1:]:
        cells = split(line)
        if cells == headers:
            continue
        if len(cells) != len(headers):
            raise ValueError("Contact columns are unclear. Export the table as CSV to preserve each row.")
        yield cells


def _rows(data, suffix):
    if suffix in (".pdf", ".txt", ".tsv"):
        yield from _text_contacts(data, suffix)
        return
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
            infos = archive.infolist()
            if len(infos) > 2000:
                raise ValueError("Workbook is too large when unpacked. Export a smaller CSV.")
            total_unpacked = 0
            for info in infos:
                with archive.open(info, "r") as member:
                    while True:
                        chunk = member.read(65536)
                        if not chunk:
                            break
                        total_unpacked += len(chunk)
                        if total_unpacked > MAX_UNZIPPED_BYTES:
                            raise ValueError("Workbook is too large when unpacked. Export a smaller CSV.")
            if "xl/workbook.xml" not in archive.namelist():
                raise ValueError("Invalid Excel workbook.")
    elif suffix != ".xls" or not data.startswith(bytes.fromhex("D0CF11E0A1B11AE1")):
        raise ValueError("Choose XLSX, XLS, CSV, TSV, TXT or a text-based PDF contact table.")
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
                candidates = [h for h in headers if re.sub(r"[\W_]", "", h.casefold()) in PHONE_FIELDS]
                if not phone_column and len(candidates) == 1:
                    phone_column = candidates[0]
                if phone_column and phone_column not in headers:
                    raise ValueError("Choose a phone column from this sheet.")
                continue
            if len(cells) > len(headers):
                raise ValueError(f"Row {line} has more values than headers.")
            fields = dict(zip(headers, cells + [""] * (len(headers) - len(cells))))
            phone, state, error = classify(fields, phone_column, local_india, seen, line)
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
        if not template and key.casefold() == "name|there":
            return contact_name(fields) or "there"
        key = next((h for h in fields if h.casefold() == key.casefold()), key)
        if key not in fields:
            if key.casefold() == "name" and contact_name(fields):
                values.append(contact_name(fields))
                return values[-1]
            raise ValueError(f"Unknown column '{key[:100]}'. Pick a column from this sheet.")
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
    def _escape(v: str) -> str:
        if (
            v.lstrip().startswith(_CSV_FORMULA_PREFIXES)
            or v.startswith(("\t", "\r", "\n"))
            or _CSV_DANGER_EMBEDDED_RE.search(v)
        ):
            return "'" + v
        return v

    stream = io.StringIO()
    csv.writer(stream).writerow(
        _escape(v) for v in (str(x if x is not None else "") for x in values)
    )
    return stream.getvalue()
