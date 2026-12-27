import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from extract import extract
from invoices import import_folder

VALID = """Invoice: pr-45
Vendor: River Stationery
Date: 14/03/2025
Currency: inr
Subtotal: 2,000.05
Tax: 0.10
Total: 2000.15
"""


class ExtractionTests(unittest.TestCase):
    def test_valid_normalization_and_exact_money(self):
        fields, reasons = extract(VALID)
        self.assertEqual(reasons, [])
        self.assertEqual(fields, dict(invoice_number="PR-45", vendor="River Stationery",
                                      invoice_date="2025-03-14", currency="INR",
                                      subtotal_paise=200005, tax_paise=10, total_paise=200015))

    def test_missing_and_uncertain(self):
        fields, reasons = extract(VALID.replace("14/03/2025", "").replace("2000.15", "200?.15"))
        self.assertIsNone(fields["invoice_date"])
        self.assertIsNone(fields["total_paise"])
        self.assertIn("date: missing", reasons)
        self.assertTrue(any("total: invalid" in r for r in reasons))

    def test_one_paisa_mismatch(self):
        self.assertIn("subtotal + tax does not equal total",
                      extract(VALID.replace("2000.15", "2000.14"))[1])

    def test_ambiguous_and_malformed_values(self):
        for text in [VALID + "Tax: 0.20", VALID.replace("03/2025", "13/2025"),
                     VALID.replace("0.10", "0.100"), VALID.replace("2,000", "20,00"),
                     VALID.replace("River", "R?ver"), VALID.replace("inr", "USD")]:
            with self.subTest(text=text):
                self.assertTrue(extract(text)[1])


class ImportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.db = self.folder / "test.db"

    def put(self, name, text):
        (self.folder / name).write_bytes(text.encode())

    def batch(self):
        return import_folder(self.folder, self.db, lambda b: (b.decode(), []))

    def test_duplicate_scans_and_repeat(self):
        self.put("a.png", VALID)
        self.put("b.png", VALID.upper().replace("14/03/2025", "2025-03-14").replace(",", ""))
        first, second = self.batch(), self.batch()
        self.assertEqual([r["status"] for r in first + second],
                         ["inserted", "duplicate", "duplicate", "duplicate"])
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM invoices").fetchone(), (1,))
            self.assertEqual(db.execute("SELECT count(*), count(distinct invoice_id), "
                                        "count(distinct raw_ocr) FROM scans").fetchone(), (4, 1, 2))

    def test_conflict_and_different_vendor(self):
        self.put("a.png", VALID)
        self.put("b.png", VALID.replace("14/03", "15/03"))
        self.put("c.png", VALID.replace("River", "Hill"))
        a, b, c = self.batch()
        self.assertEqual(b["status"], "needs_review")
        self.assertIn("invoice_date", b["reasons"][0])
        self.assertIsNone(b["invoice_id"])
        self.assertNotEqual(a["invoice_id"], c["invoice_id"])

    def test_failed_image_and_incomplete_scan_do_not_block_next(self):
        (self.folder / "a.png").write_bytes(b"\xff")
        self.put("b.png", VALID.replace("River Stationery", "[not supplied]"))
        self.put("c.png", VALID)
        a, b, c = self.batch()
        self.assertEqual([a["status"], b["status"], c["status"]],
                         ["needs_review", "needs_review", "inserted"])
        self.assertIn("processing error", a["reasons"][0])
        self.assertIn("vendor: missing", b["reasons"])
        self.assertEqual(c["raw_ocr"], VALID)

    def test_low_confidence_blocks_otherwise_valid_invoice(self):
        self.put("image.png", VALID)
        row, = import_folder(self.folder, self.db, lambda b: (b.decode(), ["low confidence"]))
        self.assertEqual(row["status"], "needs_review")
        self.assertIsNone(row["invoice_id"])


def test_iso_and_day_first_are_equivalent():
    iso = VALID.replace("14/03/2025", "2025-04-03")
    slash = VALID.replace("14/03/2025", "03/04/2025")
    fields, reasons = extract(slash)
    assert not reasons and fields["invoice_date"] == "2025-04-03"
    assert extract(iso) == (fields, [])
    assert fields["subtotal_paise"] + fields["tax_paise"] == fields["total_paise"]


def test_case_and_whitespace_keep_one_invoice_and_all_raw_scans(tmp_path):
    db = tmp_path / "ledger.db"
    texts = {"one.png": VALID, "two.png": VALID.replace("River Stationery", " RIVER   stationery ")}
    for name, text in texts.items():
        (tmp_path / name).write_bytes(text.encode())
    runs = [import_folder(tmp_path, db, lambda data: (data.decode(), [])) for _ in range(2)]
    rows = runs[0] + runs[1]
    assert [r["status"] for r in rows] == ["inserted", "duplicate", "duplicate", "duplicate"]
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT vendor_key FROM invoices").fetchall() == [("river stationery",)]
        saved = conn.execute("SELECT source, raw_ocr, invoice_id FROM scans ORDER BY id").fetchall()
        assert saved == [(name, text, rows[0]["invoice_id"]) for name, text in texts.items()] * 2


def test_missing_date_and_uncertain_digit_are_never_reconstructed(tmp_path):
    raw = VALID.replace("14/03/2025", "[not supplied]").replace("2000.15", "2?00.15")
    (tmp_path / "unknown.png").write_bytes(raw.encode())
    db = tmp_path / "ledger.db"
    row, = import_folder(tmp_path, db, lambda data: (data.decode(), []))
    assert row["status"] == "needs_review" and row["invoice_id"] is None
    assert row["fields"]["invoice_date"] is None and row["fields"]["total_paise"] is None
    assert "date: missing" in row["reasons"]
    assert any(reason.startswith("total:") for reason in row["reasons"])
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT count(*) FROM invoices").fetchone() == (0,)
        assert conn.execute("SELECT raw_ocr FROM scans").fetchone() == (raw,)


def test_unreadable_metadata_does_not_abort_batch(tmp_path, monkeypatch):
    bad = tmp_path / "a.png"
    bad.touch()
    (tmp_path / "b.png").write_bytes(VALID.encode())
    original = Path.stat

    def deny_one(path, *args, **kwargs):
        if path == bad:
            raise PermissionError("metadata denied")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", deny_one)
    failed, good = import_folder(tmp_path, tmp_path / "test.db", lambda b: (b.decode(), []))
    assert failed["status"] == "needs_review" and failed["scan_id"] is not None
    assert "metadata denied" in failed["reasons"][0]
    assert good["status"] == "inserted"


if __name__ == "__main__":
    unittest.main()
