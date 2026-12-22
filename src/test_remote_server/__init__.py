from fastmcp import FastMCP
import os
import aiosqlite

import shutil
import tempfile

BASE_DIR = os.path.dirname(__file__)
CATEGORIES_PATH = os.path.join(BASE_DIR, "categories.json")


def _resolve_db_path():
    """Pick a writable location for the SQLite DB.

    Deployed environments often mount the code directory read-only, which
    makes SQLite fail with "attempt to write a readonly database". Order:
      1. EXPENSES_DB_PATH env var (point this at a persistent volume)
      2. Bundled location, if writable (local dev)
      3. System temp dir (writable, but ephemeral across restarts)
    """
    bundled = os.path.join(BASE_DIR, "expenses.db")
    override = os.environ.get("EXPENSES_DB_PATH")
    if override:
        os.makedirs(os.path.dirname(os.path.abspath(override)), exist_ok=True)
        return override

    if os.access(BASE_DIR, os.W_OK) and (
        not os.path.exists(bundled) or os.access(bundled, os.W_OK)
    ):
        return bundled

    fallback = os.path.join(tempfile.gettempdir(), "expenses.db")
    if not os.path.exists(fallback) and os.path.exists(bundled):
        shutil.copyfile(bundled, fallback)  # seed with existing data
    return fallback


DB_PATH = _resolve_db_path()

mcp = FastMCP("ExpenseTracker")

_db_ready = False


async def init_db():
    """Create the table once, on first use."""
    global _db_ready
    if _db_ready:
        return
    async with aiosqlite.connect(DB_PATH) as c:
        await c.execute("""
            CREATE TABLE IF NOT EXISTS expenses(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                amount REAL NOT NULL,
                category TEXT NOT NULL,
                subcategory TEXT DEFAULT '',
                note TEXT DEFAULT ''
            )
        """)
        await c.commit()
    _db_ready = True


@mcp.tool()
async def add_expense(date, amount, category, subcategory="", note=""):
    '''Add a new expense entry to the database.'''
    await init_db()
    async with aiosqlite.connect(DB_PATH) as c:
        cur = await c.execute(
            "INSERT INTO expenses(date, amount, category, subcategory, note) VALUES (?,?,?,?,?)",
            (date, amount, category, subcategory, note)
        )
        await c.commit()
        return {"status": "ok", "id": cur.lastrowid}


@mcp.tool()
async def list_expenses(start_date, end_date):
    '''List expense entries within an inclusive date range.'''
    await init_db()
    async with aiosqlite.connect(DB_PATH) as c:
        cur = await c.execute(
            """
            SELECT id, date, amount, category, subcategory, note
            FROM expenses
            WHERE date BETWEEN ? AND ?
            ORDER BY id ASC
            """,
            (start_date, end_date)
        )
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in await cur.fetchall()]


@mcp.tool()
async def summarize(start_date, end_date, category=None):
    '''Summarize expenses by category within an inclusive date range.'''
    await init_db()
    async with aiosqlite.connect(DB_PATH) as c:
        query = (
            """
            SELECT category, SUM(amount) AS total_amount
            FROM expenses
            WHERE date BETWEEN ? AND ?
            """
        )
        params = [start_date, end_date]

        if category:
            query += " AND category = ?"
            params.append(category)

        query += " GROUP BY category ORDER BY category ASC"

        cur = await c.execute(query, params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in await cur.fetchall()]


@mcp.resource("expense://categories", mime_type="application/json")
def categories():
    # Read fresh each time so you can edit the file without restarting
    with open(CATEGORIES_PATH, "r", encoding="utf-8") as f:
        return f.read()

def main():
    mcp.run(transport="http", host="0.0.0.0", port=8000)

if __name__ == "__main__":
    main()