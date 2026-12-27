"""Check the assignment's two-run result without supplying any invoice values."""
import hashlib
import json
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path


def verify(directory):
    sources = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
               for p in Path("fixtures").glob("*.png")}
    assert len(sources) == 4, "expected four supplied PNGs"
    expected = [{"inserted": 2, "duplicate": 1, "needs_review": 1},
                {"duplicate": 3, "needs_review": 1}]
    with closing(sqlite3.connect((directory / "invoices.db").as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        invoices = {r["id"]: r for r in db.execute("SELECT * FROM invoices")}
        assert len(invoices) == 2
        scan_ids = set()
        for name, counts in zip(["first.json", "second.json"], expected):
            rows = json.loads((directory / name).read_text(encoding="utf-8"))
            assert Counter(r["status"] for r in rows) == counts, name
            assert {r["source"]: r["sha256"] for r in rows} == sources
            assert {r["invoice_id"] for r in rows} == set(invoices) | {None}
            for r in rows:
                scan_ids.add(r["scan_id"])
                scan = db.execute("SELECT * FROM scans WHERE id=?", (r["scan_id"],)).fetchone()
                assert r["raw_ocr"] and all(scan[k] == r[k] for k in
                                            ("source", "sha256", "raw_ocr", "status", "invoice_id"))
                assert json.loads(scan["fields_json"]) == r["fields"]
                assert json.loads(scan["reasons_json"]) == r["reasons"]
                if r["status"] == "needs_review":
                    assert r["reasons"] and r["invoice_id"] is None
                else:
                    inv = invoices[r["invoice_id"]]
                    assert not r["reasons"]
                    assert inv["subtotal_paise"] + inv["tax_paise"] == inv["total_paise"]
                    assert inv["vendor_key"] == r["fields"]["vendor"].casefold()
                    assert all(inv[k] == v for k, v in r["fields"].items() if k != "vendor")
            print(name, counts)
        assert len(scan_ids) == 8
        print("Verified two invoices, eight distinct audit entries and all four source hashes.")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run without -O to enable checks")
    verify(Path(sys.argv[1] if len(sys.argv) > 1 else "sample").resolve())
