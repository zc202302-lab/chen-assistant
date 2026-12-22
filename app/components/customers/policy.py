"""Customer activation status and its transactional update."""
from fastapi import HTTPException
from app.db import now_iso

API = 1
CUSTOMER_RUNTIME_TABLE = 'customer_runtime_v143'


def _ensure_customer_runtime_v143(conn):
    conn.execute(
        f'''CREATE TABLE IF NOT EXISTS {CUSTOMER_RUNTIME_TABLE} (
               customer_id INTEGER PRIMARY KEY REFERENCES customers(id) ON DELETE CASCADE,
               status TEXT NOT NULL DEFAULT 'active',
               updated_at TEXT NOT NULL DEFAULT ''
           )'''
    )


def _customer_status_v143(conn, customer_id: int) -> str:
    _ensure_customer_runtime_v143(conn)
    row = conn.execute(
        f'SELECT status FROM {CUSTOMER_RUNTIME_TABLE} WHERE customer_id=?',
        (int(customer_id),),
    ).fetchone()
    status = (row['status'] or 'active').strip() if row else 'active'
    return status if status in {'active', 'inactive'} else 'active'


def _customer_active_v143(conn, customer_id: int) -> bool:
    return _customer_status_v143(conn, customer_id) == 'active'


def _save_customer_status_v143(conn, customer_id: int, status: str):
    if status not in {'active', 'inactive'}:
        raise HTTPException(400, '客户状态无效')
    _ensure_customer_runtime_v143(conn)
    conn.execute(
        f'''INSERT INTO {CUSTOMER_RUNTIME_TABLE}(customer_id,status,updated_at)
            VALUES(?,?,?)
            ON CONFLICT(customer_id) DO UPDATE SET
              status=excluded.status,updated_at=excluded.updated_at''',
        (int(customer_id), status, now_iso()),
    )
    conn.execute('UPDATE customers SET updated_at=? WHERE id=?', (now_iso(), int(customer_id)))


