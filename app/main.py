import csv
import io
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import HTMLResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .database import (
    delete_invoice, find_duplicate, get_invoice, init_db, insert_invoice, list_invoices,
)
from .extractor import CATEGORY_KEYWORDS, fingerprint, parse_invoice_fields, pdf_to_clean_layout

app = FastAPI(title="Dashboard", version="1.0.0")

STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.on_event("startup")
def on_startup() -> None:
    init_db()


@app.get("/", response_class=HTMLResponse)
def serve_dashboard() -> HTMLResponse:
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(content=html)


@app.get("/api/categories")
def get_categories() -> dict:
    return {"categories": ["All", *CATEGORY_KEYWORDS.keys(), "Other"]}


@app.post("/api/upload")
async def upload_pdfs(files: list[UploadFile] = File(...)) -> dict:
    results = []
    errors = []

    for f in files:
        if not f.filename.lower().endswith(".pdf"):
            errors.append({"file_name": f.filename, "error": "Only PDF files are supported."})
            continue

        raw_bytes = await f.read()
        try:
            preview_text = pdf_to_clean_layout(raw_bytes)
        except Exception as exc:
            errors.append({"file_name": f.filename, "error": str(exc)})
            continue

        if not preview_text.strip():
            errors.append({
                "file_name": f.filename,
                "error": "No selectable text found (scanned/image PDF). Run OCR first.",
            })
            continue

        record = parse_invoice_fields(f.filename, preview_text)
        fp = fingerprint(preview_text)
        duplicate = find_duplicate(fp, record["invoice_no"], record["total_due"])
        if duplicate:
            errors.append({
                "file_name": f.filename,
                "error": f"Duplicate of invoice #{duplicate['id']} ({duplicate['file_name']}); not saved.",
            })
            continue

        record["fingerprint"] = fp
        record["id"] = insert_invoice(record)
        results.append(record)

    return {"uploaded": results, "errors": errors}


@app.get("/api/invoices")
def get_invoices(
    q: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
) -> dict:
    rows = list_invoices(q=q, category=category)
    return {"invoices": rows, "count": len(rows)}


@app.get("/api/invoices/{invoice_id}")
def get_single_invoice(invoice_id: int) -> dict:
    row = get_invoice(invoice_id)
    if not row:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return row


@app.get("/api/invoices/{invoice_id}/text", response_class=PlainTextResponse)
def download_invoice_text(invoice_id: int) -> PlainTextResponse:
    row = get_invoice(invoice_id)
    if not row:
        raise HTTPException(status_code=404, detail="Invoice not found")
    stem = Path(row["file_name"]).stem
    return PlainTextResponse(
        content=row["preview_text"],
        headers={"Content-Disposition": f'attachment; filename="{stem}.txt"'},
    )


@app.delete("/api/invoices/{invoice_id}")
def remove_invoice(invoice_id: int) -> dict:
    if not delete_invoice(invoice_id):
        raise HTTPException(status_code=404, detail="Invoice not found")
    return {"deleted": True, "id": invoice_id}


@app.get("/api/export/csv")
def export_csv(
    q: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
) -> StreamingResponse:
    rows = list_invoices(q=q, category=category)
    fields = [
        "file_name", "invoice_no", "category", "bill_from", "bill_to",
        "tax_id", "invoice_date", "due_date", "account", "subtotal",
        "tax", "total", "total_due", "payment_terms",
    ]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="invoices_export.csv"'},
    )
