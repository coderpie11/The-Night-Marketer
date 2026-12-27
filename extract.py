"""Parse the labelled, single-line fields used by the invoice template."""
import re
from datetime import datetime
from decimal import Decimal


def paise(value):
    # Reject malformed separators and extra precision instead of rounding.
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,2})?", value):
        raise ValueError
    digits = value.replace(",", "")
    if len(digits) > 22:  # Bound decimal precision before multiplying.
        raise ValueError
    result = int(Decimal(digits) * 100)
    if result > 2**63 - 1:
        raise ValueError
    return result


def invoice_date(value):
    for pattern, fmt in [(r"\d{4}-\d{2}-\d{2}", "%Y-%m-%d"),
                         (r"\d{2}/\d{2}/\d{4}", "%d/%m/%Y")]:
        if re.fullmatch(pattern, value):
            return datetime.strptime(value, fmt).date().isoformat()
    raise ValueError


def invoice_number(value):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9./_-]*", value):
        raise ValueError
    return value.upper()


def vendor(value):
    if not any(c.isalpha() for c in value) or re.search(r"[?|\[\]�]", value):
        raise ValueError
    return value


def currency(value):
    if value.upper() != "INR":
        raise ValueError
    return value.upper()


FIELDS = {
    "invoice": ("invoice_number", invoice_number),
    "vendor": ("vendor", vendor),
    "date": ("invoice_date", invoice_date),
    "currency": ("currency", currency),
    "subtotal": ("subtotal_paise", paise),
    "tax": ("tax_paise", paise),
    "total": ("total_paise", paise),
}
MISSING = {"", "-", "n/a", "unknown", "none", "not supplied", "[not supplied]", "missing"}


def extract(text):
    candidates = {label: [] for label in FIELDS}
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        label = key.strip().casefold()
        if sep and label in candidates:
            candidates[label].append(" ".join(value.split()))

    fields = {}
    reasons = []
    for label, (name, parse) in FIELDS.items():
        fields[name] = None
        values = candidates[label]
        if len(values) > 1:
            reasons.append(f"{label}: ambiguous repeated label")
        elif not values or values[0].casefold() in MISSING:
            reasons.append(f"{label}: missing")
        else:
            try:
                fields[name] = parse(values[0])
            except ValueError:
                reasons.append(f"{label}: invalid, ambiguous or unsupported {values[0]!r}")

    subtotal, tax, total = (fields[k] for k in ("subtotal_paise", "tax_paise", "total_paise"))
    if None not in (subtotal, tax, total) and subtotal + tax != total:
        reasons.append("subtotal + tax does not equal total")
    return fields, reasons
