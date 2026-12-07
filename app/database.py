import sqlite3
from pathlib import Path
from typing import Optional

DB_PATH = Path(__file__).resolve().parent.parent / "invoices.db"


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS invoices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_name TEXT NOT NULL,
                invoice_no TEXT DEFAULT '',
                category TEXT DEFAULT 'Other',
                bill_from TEXT DEFAULT '',
                bill_to TEXT DEFAULT '',
                tax_id TEXT DEFAULT '',
                invoice_date TEXT DEFAULT '',
                due_date TEXT DEFAULT '',
                account TEXT DEFAULT '',
                subtotal TEXT DEFAULT '',
                tax TEXT DEFAULT '',
                total TEXT DEFAULT '',
                total_due TEXT DEFAULT '',
                payment_terms TEXT DEFAULT '',
                preview_text TEXT NOT NULL,
                fingerprint TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        _add_fingerprint_column(conn)
        conn.commit()


def _add_fingerprint_column(conn: sqlite3.Connection) -> None:
    """Upgrade an older database: add the fingerprint column and fill it for existing rows."""
    from .extractor import fingerprint

    columns = {row[1] for row in conn.execute("PRAGMA table_info(invoices)")}
    if "fingerprint" not in columns:
        conn.execute("ALTER TABLE invoices ADD COLUMN fingerprint TEXT DEFAULT ''")
    for row_id, preview_text in conn.execute(
        "SELECT id, preview_text FROM invoices WHERE fingerprint IS NULL OR fingerprint = ''"
    ).fetchall():
        conn.execute("UPDATE invoices SET fingerprint = ? WHERE id = ?", (fingerprint(preview_text), row_id))


def find_duplicate(fp: str, invoice_no: str, total_due: str) -> Optional[dict]:
    """Return the stored invoice this one duplicates, or None.

    A duplicate is either the same content (same fingerprint), or the same invoice
    number and amount due (catches the same invoice with a different layout).
    """
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, file_name FROM invoices WHERE fingerprint = ? LIMIT 1", (fp,)
        ).fetchone()
        if not row and invoice_no:
            row = conn.execute(
                "SELECT id, file_name FROM invoices WHERE invoice_no = ? AND total_due = ? LIMIT 1",
                (invoice_no, total_due),
            ).fetchone()
        return dict(row) if row else None


def insert_invoice(data: dict) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO invoices (
                file_name, invoice_no, category, bill_from, bill_to, tax_id,
                invoice_date, due_date, account, subtotal, tax, total,
                total_due, payment_terms, preview_text, fingerprint
            ) VALUES (
                :file_name, :invoice_no, :category, :bill_from, :bill_to, :tax_id,
                :invoice_date, :due_date, :account, :subtotal, :tax, :total,
                :total_due, :payment_terms, :preview_text, :fingerprint
            )
            """,
            data,
        )
        conn.commit()
        return cur.lastrowid


def list_invoices(q: Optional[str] = None, category: Optional[str] = None) -> list[dict]:
    sql = "SELECT * FROM invoices WHERE 1=1"
    params: list = []

    if category and category != "All":
        sql += " AND category = ?"
        params.append(category)

    if q:
        like = f"%{q.strip()}%"
        sql += """ AND (
            file_name LIKE ? OR invoice_no LIKE ? OR category LIKE ? OR
            bill_from LIKE ? OR bill_to LIKE ? OR tax_id LIKE ? OR
            invoice_date LIKE ? OR due_date LIKE ? OR account LIKE ? OR
            subtotal LIKE ? OR tax LIKE ? OR total LIKE ? OR
            total_due LIKE ? OR payment_terms LIKE ? OR preview_text LIKE ?
        )"""
        params.extend([like] * 15)

    sql += " ORDER BY id DESC"
    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]


def get_invoice(invoice_id: int) -> Optional[dict]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
        return dict(row) if row else None


def delete_invoice(invoice_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM invoices WHERE id = ?", (invoice_id,))
        conn.commit()
        return cur.rowcount > 0



PARSED_FIELDS = [
    "invoice_no", "category", "bill_from", "bill_to", "tax_id",
    "invoice_date", "due_date", "account", "subtotal", "tax",
    "total", "total_due", "payment_terms",
]


def reparse_all(db_path: Path = DB_PATH, backup: bool = True) -> int:
    """Re-run field extraction on every stored invoice.

    Only the parsed fields are rewritten; file names, preview text and created_at
    are left alone. A backup copy of the database is written first.
    Run from the project root with: python -m app.database
    """
    from datetime import datetime
    import shutil

    from .extractor import parse_invoice_fields

    if backup:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_path = db_path.with_name(f"{db_path.stem}.backup-{stamp}{db_path.suffix}")
        shutil.copy2(db_path, backup_path)
        print(f"Backup written to {backup_path}")

    assignments = ", ".join(f"{field} = ?" for field in PARSED_FIELDS)
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute("SELECT id, file_name, preview_text FROM invoices").fetchall()
        for row_id, file_name, preview_text in rows:
            parsed = parse_invoice_fields(file_name, preview_text)
            values = [parsed[field] for field in PARSED_FIELDS]
            conn.execute(f"UPDATE invoices SET {assignments} WHERE id = ?", [*values, row_id])
        conn.commit()
    finally:
        conn.close()
    return len(rows)


if __name__ == "__main__":
    print(f"Re-parsed {reparse_all()} invoice(s).")
