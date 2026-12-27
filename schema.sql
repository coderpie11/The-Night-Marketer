PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY,
    vendor_key TEXT NOT NULL,
    vendor TEXT NOT NULL,
    invoice_number TEXT NOT NULL,
    invoice_date TEXT NOT NULL,
    currency TEXT NOT NULL CHECK (currency = 'INR'),
    subtotal_paise INTEGER NOT NULL CHECK (subtotal_paise >= 0),
    tax_paise INTEGER NOT NULL CHECK (tax_paise >= 0),
    total_paise INTEGER NOT NULL CHECK (total_paise = subtotal_paise + tax_paise),
    UNIQUE (vendor_key, invoice_number)
) STRICT;

-- One audit row per attempt, including repeats and failed reads.
CREATE TABLE IF NOT EXISTS scans (
    id INTEGER PRIMARY KEY,
    scanned_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    source TEXT NOT NULL,
    sha256 TEXT,
    raw_ocr TEXT,
    fields_json TEXT NOT NULL,
    reasons_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('inserted', 'duplicate', 'needs_review')),
    invoice_id INTEGER REFERENCES invoices(id),
    CHECK ((status = 'needs_review') = (invoice_id IS NULL))
) STRICT;
