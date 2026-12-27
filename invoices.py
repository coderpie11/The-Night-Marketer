"""Import a directory of invoice scans with local Tesseract."""
import argparse
import csv
import hashlib
import json
import shutil
import sqlite3
import stat
import subprocess
import tempfile
from collections import Counter
from contextlib import closing
from pathlib import Path

from extract import extract

SCHEMA = Path(__file__).with_name("schema.sql")
IMAGES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}
MIN_CONFIDENCE = 70


def recognize(data, executable):
    """Produce both unedited text and word confidences in one OCR pass."""
    # Tesseract can interpret plain text as a list of filenames.
    if not data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8", b"BM", b"II*\0", b"MM\0*")):
        raise ValueError("unrecognized or damaged image header")
    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory) / "ocr"
        proc = subprocess.run(
            [executable, "stdin", str(base), "-l", "eng", "--psm", "6", "txt", "tsv"],
            input=data, capture_output=True, timeout=30,
        )
        if proc.returncode:
            raise RuntimeError(proc.stderr.decode("utf-8", "replace").strip()[:500])
        raw = base.with_suffix(".txt").read_bytes().decode("utf-8")
        warnings = []
        try:
            with base.with_suffix(".tsv").open(encoding="utf-8") as stream:
                words = [r for r in csv.DictReader(stream, delimiter="\t", quoting=csv.QUOTE_NONE)
                         if r["level"] == "5" and r["text"]]
            if not words:
                warnings.append("no OCR word scores")
            for word in words:
                score = float(word["conf"])  # Confidence only. Money never uses float.
                if score < MIN_CONFIDENCE:
                    warnings.append(f"low OCR confidence for {word['text']!r} ({score:.1f}/100)")
        except (OSError, KeyError, ValueError, TypeError, csv.Error) as exc:
            warnings.append(f"cannot read OCR confidence: {exc}")
        return raw, warnings


def match_invoice(db, fields):
    params = dict(fields, vendor_key=fields["vendor"].casefold())
    added = db.execute("""
        INSERT INTO invoices (vendor_key, vendor, invoice_number, invoice_date,
                              currency, subtotal_paise, tax_paise, total_paise)
        VALUES (:vendor_key, :vendor, :invoice_number, :invoice_date,
                :currency, :subtotal_paise, :tax_paise, :total_paise)
        ON CONFLICT(vendor_key, invoice_number) DO NOTHING
    """, params)
    if added.rowcount:
        return "inserted", added.lastrowid, []

    existing = db.execute("""
        SELECT * FROM invoices WHERE vendor_key=:vendor_key AND invoice_number=:invoice_number
    """, params).fetchone()
    differences = [k for k in fields if k != "vendor" and fields[k] != existing[k]]
    if differences:
        return "needs_review", None, [
            f"conflict with invoice {existing['id']} on {', '.join(differences)}"
        ]
    return "duplicate", existing["id"], []


def save(db, record):
    """Commit invoice and audit entry together or roll both back."""
    with db:
        status, invoice_id = "needs_review", None
        if not record["reasons"]:
            status, invoice_id, reasons = match_invoice(db, record["fields"])
            record["reasons"].extend(reasons)
        scan = db.execute("""
            INSERT INTO scans (source, sha256, raw_ocr, fields_json, reasons_json, status, invoice_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (record["source"], record["sha256"], record["raw_ocr"],
              json.dumps(record["fields"]), json.dumps(record["reasons"]), status, invoice_id))
    record.update(scan_id=scan.lastrowid, status=status, invoice_id=invoice_id)


def process(db, path, ocr):
    record = dict(source=path.name, sha256=None, raw_ocr=None, fields={}, reasons=[],
                  status="needs_review", scan_id=None, invoice_id=None)
    try:
        # Metadata access can fail before read_bytes, for example on a protected scan.
        if not stat.S_ISREG(path.stat().st_mode):
            return None
        data = path.read_bytes()
        record["sha256"] = hashlib.sha256(data).hexdigest()
        raw, warnings = ocr(data)
        record["raw_ocr"] = raw
        fields, reasons = extract(raw)
        record.update(fields=fields, reasons=reasons + warnings)
    except Exception as exc:  # Isolate file, OCR and parser failures at the scan boundary.
        record["reasons"].append(f"processing error: {type(exc).__name__}: {exc}")
    try:
        save(db, record)
    except sqlite3.Error as exc:
        record["reasons"].append(f"database error: {exc}")
    return record


def import_folder(folder, database, ocr):
    with closing(sqlite3.connect(database)) as db:
        db.row_factory = sqlite3.Row
        db.executescript(SCHEMA.read_text(encoding="utf-8"))
        rows = []
        for path in sorted(folder.iterdir()):
            if path.suffix.lower() in IMAGES:
                row = process(db, path, ocr)
                if row is not None:
                    rows.append(row)
        return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--db", type=Path, default=Path("invoices.db"))
    parser.add_argument("--report", type=Path, default=Path("report.json"))
    parser.add_argument("--tesseract", default=shutil.which("tesseract") or
                        r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    args = parser.parse_args()
    if not args.folder.is_dir():
        parser.error("input directory does not exist")
    if args.report.suffix.lower() != ".json" or args.db.resolve() == args.report.resolve():
        parser.error("use a separate .json file for the report")
    if not shutil.which(args.tesseract):
        parser.error("Tesseract unavailable. Set --tesseract to its executable path.")
    for output in (args.db, args.report):
        output.parent.mkdir(parents=True, exist_ok=True)
    rows = import_folder(args.folder, args.db, lambda data: recognize(data, args.tesseract))
    args.report.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(rows)} scans", dict(Counter(row["status"] for row in rows)))
    if not rows or any(row["scan_id"] is None for row in rows):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
