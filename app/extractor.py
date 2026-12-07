import hashlib
import io
import re
from typing import Union
import pdfplumber

TARGET_WIDTH = 74
Y_TOLERANCE = 5.0
SECTION_GAP = 24.0

CATEGORY_KEYWORDS = {
    "Food & Dining": [
        "restaurant", "cafe", "coffee", "catering", "bakery", "bistro", "kitchen",
        "food", "beverage", "meal", "pizza", "burger", "dining", "grocery",
    ],
    "Healthcare & Hospital": [
        "hospital", "clinic", "medical", "pharmacy", "health", "dental", "diagnostic",
        "laboratory", "patient", "doctor", "radiology", "surgical", "therapy",
    ],
    "Consulting & Professional Services": [
        "consulting", "consultant", "advisory", "strategy", "engagement", "hourly rate",
        "audit report", "professional services", "management", "coaching",
    ],
    "Construction & Real Estate": [
        "lumber", "framing", "concrete", "roofing", "plumbing", "drywall", "permit",
        "retainage", "contractor", "construction", "renovation", "architect", "architectural",
        "real estate",
    ],
    "Energy & Utilities": [
        "energy", "solar", "inverter", "thermostat", "electric", "power", "water",
        "gas", "utility", "kwh", "retrofit", "lighting",
    ],
    "Automobile & Fleet": [
        "auto", "automobile", "vehicle", "car", "tire", "oil change", "brake",
        "garage", "mechanic", "fleet", "dealership", "engine", "alignment",
    ],
    "Transport & Logistics": [
        "freight", "shipping", "logistics", "courier", "delivery", "cargo",
        "transport", "trucking", "airway", "customs", "warehousing", "dispatch",
    ],
    "Retail & E-Commerce": [
        "retail", "store", "merchandise", "apparel", "electronics", "sku",
        "pos", "shop", "order #", "ecommerce", "clothing", "furniture",
    ],
    "IT & Software": [
        "software", "saas", "cloud", "hosting", "license", "subscription",
        "server", "api", "domain", "cybersecurity", "development", "tech",
    ],
    "Telecommunications": [
        "telecom", "internet", "broadband", "mobile", "wireless", "fiber", "bandwidth",
    ],
    "Legal & Accounting": [
        "legal", "attorney", "law firm", "litigation", "tax filing", "bookkeeping",
        "cpa", "notary", "chartered accountant",
    ],
    "Travel & Hospitality": [
        "hotel", "flight", "airline", "lodging", "resort", "booking", "room charge",
    ],
    "Manufacturing & Wholesale": [
        "manufacturing", "wholesale", "raw material", "steel", "packaging", "factory",
    ],
}


def pdf_to_clean_layout(
    source: Union[str, bytes, io.BytesIO],
    target_width: int = TARGET_WIDTH,
    y_tol: float = Y_TOLERANCE,
    section_gap: float = SECTION_GAP,
) -> str:
    stream = io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else source
    lines_out: list[str] = []

    with pdfplumber.open(stream) as pdf:
        for page_num, page in enumerate(pdf.pages, start=1):
            words = page.extract_words(keep_blank_chars=False, x_tolerance=2, y_tolerance=3)
            if not words:
                continue

            min_x = min(w["x0"] for w in words)
            max_x = max(w["x1"] for w in words)
            scale = (target_width - 1) / max(max_x - min_x, 1)

            words.sort(key=lambda w: ((w["top"] + w["bottom"]) / 2, w["x0"]))
            rows = []
            for w in words:
                yc = (w["top"] + w["bottom"]) / 2
                if rows and abs(yc - rows[-1]["yc"]) <= y_tol:
                    rows[-1]["words"].append(w)
                else:
                    rows.append({"yc": yc, "words": [w]})

            if page_num > 1:
                lines_out.append("")

            prev_yc = None
            for row in rows:
                if prev_yc is not None and (row["yc"] - prev_yc) > section_gap:
                    lines_out.append("")
                prev_yc = row["yc"]

                buf = [" "] * target_width
                cursor = 0
                for w in sorted(row["words"], key=lambda x: x["x0"]):
                    col = max(cursor, int(round((w["x0"] - min_x) * scale)))
                    text = w["text"]
                    if col + len(text) > len(buf):
                        buf.extend([" "] * (col + len(text) - len(buf)))
                    for i, ch in enumerate(text):
                        buf[col + i] = ch
                    cursor = col + len(text) + 1
                lines_out.append("".join(buf).rstrip())

    return "\n".join(lines_out)



_KEYWORD_PATTERNS = {
    cat: [re.compile(r"(?<![a-z0-9])" + re.escape(kw) + r"(?:s|es)?(?![a-z0-9])") for kw in kws]
    for cat, kws in CATEGORY_KEYWORDS.items()
}


def fingerprint(preview_text: str) -> str:
    """Content hash used to detect the same invoice uploaded again under another file name.

    Whitespace is normalised first, so layout spacing differences don't matter.
    """
    normalized = " ".join(preview_text.split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def classify_category(text: str) -> str:
    lower = text.lower()
    header = "\n".join(lower.splitlines()[:3])
    best_cat = "Other"
    best_score = 0
    for cat, patterns in _KEYWORD_PATTERNS.items():
        score = sum(1 for pat in patterns if pat.search(lower))
        score += sum(1 for pat in patterns if pat.search(header))
        if score > best_score:
            best_score = score
            best_cat = cat
    return best_cat



_COLUMN_RE = re.compile(r"\S.*?(?=\s{4,}|\s*$)")

_LABEL_START_RE = re.compile(
    r"^(?:invoice|inv|bill\s+(?:to|no|number|date|from)|date|due|issue|tax\s+point|terms?|"
    r"payment|account|po|customer\s+(?:po|id|no|ref)|total|sub\s*-?\s*total|balance|amount|"
    r"currency|description|qty|job\s+ref|reference|ref|sector|registration|company\s+no)\b",
    re.I,
)

_NAME_LABEL_RE = re.compile(
    r"^(?:customer|client|name|company|bill\s*to|invoice\s*to|sold\s*to|ship\s*to|job\s*site|"
    r"from|to|vendor|supplier|deliver(?:\s*/\s*invoice)?\s*to|invoice|tax\s+invoice|bill|receipt)$",
    re.I,
)

_TAX_OR_CONTACT_RE = re.compile(
    r"@|www\.|\(\d{3}\)|\b(?:tax\s*id|vat|gst|gstin|tps|tvq|abn|reg(?:istration)?\s*no|"
    r"tel|phone|fax|e-?mail|bank|bsb|sort\s*code|iban)\b",
    re.I,
)

_ID_ONLY_RE = re.compile(r"^[A-Za-z0-9\-/_.]*\d[A-Za-z0-9\-/_.]*$")

_TRAILING_LABEL_RE = re.compile(
    r"\s+(?:(?:invoice|service|issue|delivery|due|payment|pay|tax|customer|bill|job|"
    r"account|currency|reference|ref|sales)\s+){0,2}"
    r"(?:invoice|date|due|number|no\.?|terms|account|po|phone|email|tel|currency|"
    r"tax\s*point|ref(?:erence)?|job\s*ref)\s*[#:].*$",
    re.I,
)

_BANK_LINE_RE = re.compile(r"\b(?:bank|bsb|sort\s*code|iban|swift|routing)\b|direct\s+deposit", re.I)


def _clean(text: str) -> str:
    """Drop trailing 'Label: value' fragments and collapse whitespace."""
    text = _TRAILING_LABEL_RE.sub("", text)
    return re.sub(r"\s+", " ", text).strip(" ,;:|/")


def _columns(line: str) -> list[str]:
    return [m.group(0).strip() for m in _COLUMN_RE.finditer(line) if m.group(0).strip()]


def _column_text(line: str, col: int) -> str:
    """Text of `line` that starts at the word nearest to column `col` (layout-aware)."""
    starts = [m.start() for m in re.finditer(r"\S+", line)]
    if not starts:
        return ""
    start = min(starts, key=lambda s: abs(s - col))
    cols = _columns(line[start:])
    return cols[0] if cols else ""


def _is_label_or_header(text: str) -> bool:
    t = text.strip(" /:-|")
    return (
        not t
        or t.endswith(":")
        or bool(_NAME_LABEL_RE.match(t))
        or bool(_LABEL_START_RE.match(t))
    )


def _is_skippable_detail(text: str) -> bool:
    return bool(_TAX_OR_CONTACT_RE.search(text) or _ID_ONLY_RE.match(text))


def _find_first(patterns: list[str], text: str, flags: int = re.IGNORECASE) -> str:
    for pat in patterns:
        m = re.search(pat, text, flags)
        if m:
            return m.group(1).strip()
    return ""



_BILL_FROM_LABEL_RE = re.compile(r"^\s*(?:bill\s+from|from|vendor|supplier|seller)(?![A-Za-z])\s*:?", re.I)
_BILL_TO_LABEL_RE = re.compile(
    r"(?<![A-Za-z])(?:bill\s*to|sold\s*to|invoice\s*to|ship\s*to|"
    r"deliver(?:\s*/\s*invoice)?\s*to|client|customer(?![ \t]*(?:po|id|no|ref|number|#)))(?![A-Za-z])",
    re.I,
)
_KV_NAME_RE = re.compile(r"\b(?:customer|client|bill\s*to)\s+name\s*:\s*(.+)$", re.I)
_KV_COMPANY_RE = re.compile(r"\bcompany\s+name\s*:\s*(.+)$", re.I)


def _extract_bill_from(lines: list[str]) -> str:
    for i, line in enumerate(lines):
        m = _BILL_FROM_LABEL_RE.match(line)
        if not m:
            continue
        col = len(line) - len(line.lstrip())
        cols = _columns(line[m.end():])
        if cols:
            first = cols[0].lstrip(" :/").strip()
            if not _is_label_or_header(first) and not _is_skippable_detail(first):
                return _clean(first)
        if i + 1 < len(lines):
            text = _column_text(lines[i + 1], col)
            if text and not _is_label_or_header(text) and not _is_skippable_detail(text):
                return _clean(text)
        break

    for line in lines[:6]:
        cols = _columns(line)
        if not cols:
            continue
        first = cols[0]
        if ":" in first or _is_label_or_header(first) or _is_skippable_detail(first):
            continue
        if re.fullmatch(r"(?:tax\s+)?invoice|bill|receipt|sample.*", first, re.I):
            continue
        return _clean(first)
    return ""


def _extract_bill_to(lines: list[str]) -> str:
    name = company = ""
    for line in lines:
        if not name:
            m = _KV_NAME_RE.search(line)
            if m:
                name = _clean(m.group(1))
        if not company:
            m = _KV_COMPANY_RE.search(line)
            if m:
                company = _clean(m.group(1))
    if name or company:
        return ", ".join(p for p in (name, company) if p)

    for i, line in enumerate(lines):
        m = _BILL_TO_LABEL_RE.search(line)
        if not m:
            continue
        col = m.start()
        parts = []
        cols = _columns(line[m.end():])
        if cols:
            first = cols[0].lstrip(" :/").strip()
            if not _is_label_or_header(first) and not _is_skippable_detail(first):
                parts.append(_clean(first))
        for nxt in lines[i + 1:i + 5]:
            text = _column_text(nxt, col)
            if not text or _is_label_or_header(text):
                break
            if _is_skippable_detail(text):
                continue
            parts.append(_clean(text))
        return ", ".join(p for p in parts if p)
    return ""



_AMOUNT = (
    r"((?:[$£€₹¥][ \t]*\d[\d,]*(?:\.\d{1,2})?"
    r"|\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?"
    r"|\d+\.\d{2})(?![\d,.])"
    r"(?:[ \t]*(?:EUR|USD|GBP|INR|CAD|AUD|JPY))?)"
    r"(?![ \t]*%)"
)
_ID = r"([A-Za-z0-9][A-Za-z0-9\-/]*\d[A-Za-z0-9\-/]*)"

_INVOICE_NO_PATTERNS = [
    rf"\bInvoice[ \t]*(?:No\.?|Number|#)[ \t]*:?[ \t]*{_ID}",
    rf"\bBill[ \t]*(?:No\.?|Number|#)[ \t]*:[ \t]*{_ID}",
    rf"\bReceipt[ \t]*(?:No\.?|#)[ \t]*:[ \t]*{_ID}",
]

_TAX_ID_PATTERNS = [
    r"\b(?:Tax[ \t]*ID|VAT[ \t]*(?:Reg[ \t]*)?No\.?|GSTIN|GST[ \t]*No\.?|GST|TPS|EIN|TIN|"
    r"Registration[ \t]*No\.?)[ \t]*:[ \t]*([A-Za-z0-9][A-Za-z0-9\-]*)",
    r"\bABN[ \t]*:?[ \t]*(\d{2}(?:[ \t]\d{3}){3})",
]

_DATE_PATTERNS = [
    r"\b(?:invoice|bill|issue)[ \t]+date[ \t]*:?[ \t]*([^\n]+)",
    r"\bdate[ \t]+of[ \t]+issue[ \t]*:?[ \t]*([^\n]+)",
    r"\btax[ \t]+point[ \t]*:?[ \t]*([^\n]+)",
    r"(?<!due )(?<!service )(?<!delivery )(?<!payment )\bdate[ \t]*:[ \t]*([^\n]+)",
]

_DUE_PATTERNS = [
    r"\b(?:due[ \t]+date|date[ \t]+due|payment[ \t]+due)[ \t]*:?[ \t]*([^\n]+)",
    r"\bpay[ \t]+by[ \t]*:[ \t]*([^\n]+)",
    r"\bdue[ \t]*:[ \t]*([^\n]+)",
]

_ACCOUNT_RE = (
    r"\b(?:account(?:[ \t]*(?:no\.?|id))?|customer[ \t]*id|po[ \t]*(?:number|no\.?|#)|"
    r"permit[ \t]*number)[ \t]*:[ \t]*([A-Za-z0-9_\-/]+)"
)

_SUBTOTAL_RE = (
    rf"\b(?:sub\s*-?\s*total|net\s+amount|goods\s+total)\b(?:[ \t]*\([^)\n]*\))?[ \t]*:?[ \t]*{_AMOUNT}"
)

_TAX_RE = (
    r"\b(?:sales\s+tax|vat|gst|tps|tvq|tax)\b"
    r"(?:[ \t]*(?:@[ \t]*[\d.]+%|\([^)\n]*\)|\d+(?:\.\d+)?%))?"
    rf"[ \t]*:?[ \t]*{_AMOUNT}"
)

_TOTAL_PATTERNS = [
    rf"\b(?:grand\s+total|total\s+amount)\b[ \t]*:?[ \t]*{_AMOUNT}",
    rf"(?<!goods )\bTOTAL\b(?![ \t]+(?:VAT|TAX|GST|TPS|TVQ|QST|DUE|PAYABLE|AMOUNT)\b)"
    rf"(?:[ \t]+[A-Z]{{3}}\b)?(?:[ \t]*\([^)\n]*\))?[ \t]*:?[ \t]*{_AMOUNT}",
]

_TOTAL_DUE_PATTERNS = [
    rf"\b(?:total\s+due|total\s+payable|balance\s+(?:due|payable)|amount\s+due)\b[ \t]*:?[ \t]*{_AMOUNT}",
]

_TERMS_PATTERNS = [
    r"(Payment\s+Terms[ \t]*:[ \t]*[^\n]+)",
    r"(Payment\s+Method[ \t]*:[ \t]*[^\n]+)",
    r"(Payment\s+by\s+[^\n]+)",
    r"(Pay(?:able)?\s+(?:within|on\s+or\s+before)\s+[^\n]+)",
    r"\b(Terms[ \t]*:[ \t]*[^\n]+)",
    r"\b(Net\s+\d+\s*(?:days?)?)\b",
]


def parse_invoice_fields(file_name: str, preview_text: str) -> dict:
    lines = preview_text.splitlines()
    text_no_bank = "\n".join(line for line in lines if not _BANK_LINE_RE.search(line))

    invoice_no = _find_first(_INVOICE_NO_PATTERNS, preview_text)
    tax_id = _find_first(_TAX_ID_PATTERNS, preview_text)
    invoice_date = _clean(_find_first(_DATE_PATTERNS, preview_text))
    due_date = _clean(_find_first(_DUE_PATTERNS, preview_text))
    account = _find_first([_ACCOUNT_RE], text_no_bank)
    subtotal = _find_first([_SUBTOTAL_RE], preview_text)
    tax = _find_first([_TAX_RE], preview_text)

    total_due = _find_first(_TOTAL_DUE_PATTERNS, preview_text)
    total = _find_first(_TOTAL_PATTERNS, preview_text) or total_due
    if not total_due:
        total_due = total

    terms_parts = []
    for pat in _TERMS_PATTERNS:
        m = re.search(pat, preview_text, re.I)
        if m:
            val = m.group(1).strip()
            if val not in terms_parts and not any(val in p for p in terms_parts):
                terms_parts.append(val)
    payment_terms = " | ".join(terms_parts)

    return {
        "file_name": file_name,
        "invoice_no": invoice_no,
        "category": classify_category(preview_text),
        "bill_from": _extract_bill_from(lines),
        "bill_to": _extract_bill_to(lines),
        "tax_id": tax_id,
        "invoice_date": invoice_date,
        "due_date": due_date,
        "account": account,
        "subtotal": subtotal,
        "tax": tax,
        "total": total,
        "total_due": total_due,
        "payment_terms": payment_terms,
        "preview_text": preview_text,
    }
