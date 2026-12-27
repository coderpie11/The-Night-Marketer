# The Night Marketer — Junior Python Developer Practical Task

Local Tesseract OCR → normalization and validation → SQLite → JSON review report

The CLI reads each [synthetic invoice](https://thenightmarketer.com/client/hiring/python-digitization-v1.html), extracts seven fields and stores valid invoices. Every scan appears in the report with its filename, raw OCR, parsed fields, status and review reasons. No cloud service or API key is required.

## Files

```text
.
├── .gitignore
├── README.md
├── invoices.py
├── extract.py
├── schema.sql
├── verify.py
├── test_invoices.py
├── requirements.txt
├── fixtures/
│   ├── invoice-101.png
│   ├── invoice-101-copy.png
│   ├── invoice-102.png
│   └── invoice-103-review.png
└── sample/
    ├── first.json
    ├── second.json
    └── invoices.db
```

## Setup

Use Python 3.13, SQLite 3.37+ for STRICT tables and Tesseract 5 with English data. The CLI uses the Python standard library. Only the test suite needs pytest. Run commands from the project root.

### Windows PowerShell

```powershell
winget install --id Python.Python.3.13 --exact --source winget
winget install --id tesseract-ocr.tesseract --exact --source winget
```

Keep English data selected. Reopen PowerShell in the project folder.

```powershell
& 'C:\Program Files\Tesseract-OCR\tesseract.exe' --list-langs
py -3.13 -m pip install -r requirements.txt
py -3.13 -m pytest -q
py -3.13 verify.py sample
```

The CLI checks PATH and falls back to `C:\Program Files\Tesseract-OCR\tesseract.exe`. For a custom installation, add `--tesseract 'D:\OCR\tesseract.exe'` to each import command.

### Linux (Debian or Ubuntu)

```sh
sudo apt update
sudo apt install -y python3 python3-venv tesseract-ocr tesseract-ocr-eng
python3 -m venv "$HOME/.venvs/tnm-ocr"
```

### macOS (Homebrew)

```sh
brew install python@3.13 tesseract
python3.13 -m venv "$HOME/.venvs/tnm-ocr"
```

### Linux and macOS checks

```sh
. "$HOME/.venvs/tnm-ocr/bin/activate"
python --version
python -c "import sqlite3; print(sqlite3.sqlite_version)"
tesseract --list-langs
python -m pip install -r requirements.txt
python -m pytest -q
python verify.py sample
```

Check that `eng` is listed. Linux distributions supply different Python versions. Use Python 3.10+ for pytest 9 and check the SQLite version above.

## Reproduce both imports

**The bundled database already contains both runs.** The checks above verify it directly. To reproduce the results from zero, run one of these blocks from the project root. Each creates a temporary working copy without the existing database and prints its location. The original samples stay intact.

### Windows PowerShell

```powershell
$run = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))
Copy-Item invoices.py,extract.py,schema.sql,verify.py,fixtures -Destination $run.FullName -Recurse
Push-Location $run.FullName
Get-Location
py -3.13 invoices.py fixtures/ --db sample/invoices.db --report sample/first.json
py -3.13 invoices.py fixtures/ --db sample/invoices.db --report sample/second.json
py -3.13 verify.py sample
Pop-Location
```

### Linux or macOS with the virtual environment active

```sh
run=$(mktemp -d)
cp -R invoices.py extract.py schema.sql verify.py fixtures "$run/"
(
  cd "$run" || exit 1
  pwd
  python invoices.py fixtures/ --db sample/invoices.db --report sample/first.json
  python invoices.py fixtures/ --db sample/invoices.db --report sample/second.json
  python verify.py sample
)
```

| Report | Inserted | Duplicate | needs_review | Invoices in DB | Scans in DB |
|---|---:|---:|---:|---:|---:|
| [Run 1](sample/first.json) | 2 | 1 | 1 | 2 | 4 |
| [Run 2](sample/second.json) | 0 | 3 | 1 | 2 | 8 |

`verify.py` checks SQLite integrity, foreign keys, source hashes and the links between both reports and the database. Each additional import writes new scan history.

## Database and validation

- **invoices** stores accepted records. The parser collapses vendor whitespace, case-folds the vendor key and uppercases invoice numbers. Different suppliers can issue the same number, so `UNIQUE (vendor_key, invoice_number)` prevents repeat imports while keeping suppliers distinct. Conflicting values for an existing key require review. Vendor spelling changes can still split one supplier into two.
- **scans** stores each attempt, including duplicate and failed reads, with a timestamp, filename, SHA-256, raw OCR, parsed fields, reasons and an optional invoice ID. Each scan and any new invoice commit in one transaction. A failed image does not block the next image.
- **Money** uses Decimal for parsing and integer paise for storage. The parser accepts INR with optional thousands commas and up to two decimal places. SQLite enforces `CHECK (total_paise = subtotal_paise + tax_paise)`.
- **Input** assumes single-page English invoices with one labelled field per line. Dates use ISO `YYYY-MM-DD` or `DD/MM/YYYY` and normalize to ISO. Missing, repeated or malformed fields, mismatched totals and word confidence below 70 trigger review. OCR versions can produce different readings.
- **Uncertain data** stays visible. In `invoice-103-review.png`, the date is absent and the total reads `11?0.00`. Tesseract returned `1170.00` at 17.5/100 confidence. The amounts do not balance. The report preserves the reading without inferring a digit or inserting an invoice.

## Future correction and retries

Start a human review queue with `SELECT * FROM scans WHERE status = 'needs_review';`. Keep the original scan immutable. Record the scan ID, reviewer, timestamp, old and corrected values and reason in a separate audit table. Revalidate before approval.

In `process`, retry transient I/O errors with a short backoff. For low OCR confidence, retry a deskewed or contrast-adjusted copy. Limit retries to two, log each attempt and send unresolved cases to review. Human correction and automatic retries are future work.

## Prior database issue — Bharat Fintech Intelligence

I built this solo project with FastAPI, SQLite and Next.js. On Render’s 512 MB tier, rebuilding market data at startup caused out-of-memory crashes. I switched to a pre-built gzipped SQLite snapshot (`bfi.db.gz`) so boot no longer allocated memory for a full dataset rebuild. Restoring the snapshot still uses memory.

Market refreshes also held up API reads for 50–120 seconds. I added stale-while-revalidate caching with throttled background refreshes. Cached reads could return immediately while data refreshed, at the cost of temporarily serving older results. I was responsible for 100% of the work on both fixes.

## AI use and verification

I used Codex and Gemini for scaffolding, edge-case auditing and documentation. Codex generated the CLI, schema and tests and ran the local checks. The implementation, OCR imports, database constraints and tests were verified locally on Windows with Python 3.13.15, SQLite 3.50.4 and Tesseract 5.5.6. Linux and macOS instructions were not executed. The assessment took approximately 15 minutes of active assisted work, excluding personal study time.
