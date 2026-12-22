import sqlite3
from app.v0212_routes import customer_has_payment_rows, _payment_snapshot_base_v0212

def test_payment_board():
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    conn.executescript("""
    CREATE TABLE customers(id INTEGER PRIMARY KEY);
    INSERT INTO customers VALUES(1);
    CREATE TABLE invoice_groups(id INTEGER, name TEXT);
    CREATE TABLE services(id INTEGER PRIMARY KEY, customer_id INTEGER, invoice_group_id INTEGER,
        sort_order INTEGER, source_row INTEGER, payment_interval_months INTEGER,
        next_payment_date TEXT, payment_schedule_mode TEXT, inactive_from_period TEXT);
    INSERT INTO services VALUES(1,1,NULL,0,1,1,'','legacy','');
    CREATE TABLE payment_date_preparations(customer_id INTEGER, period TEXT, items_json TEXT);
    CREATE TABLE customer_payment_runs(id INTEGER, customer_id INTEGER, period TEXT, paid_at TEXT);
    """)
    def visible():
        return customer_has_payment_rows(conn, 1, '2026-12')
    assert visible()
    conn.execute("INSERT INTO service_runtime_v0212(service_id,status) VALUES(1,'inactive')")
    assert not visible()
    assert not _payment_snapshot_base_v0212(conn, 1, '2026-12')[0]
    conn.execute("UPDATE service_runtime_v0212 SET status='active',deferred_until_period='2027-01'")
    assert not visible()
    conn.execute("UPDATE services SET payment_schedule_mode='specified',next_payment_date='2026-12-21'")
    assert visible()
    conn.execute("UPDATE services SET next_payment_date='2027-01-21'")
    assert not visible()
    conn.execute("""INSERT INTO payment_date_preparations VALUES(1,'2026-12','[{"id":1}]')""")
    assert visible()
    conn.execute("DELETE FROM payment_date_preparations")
    conn.execute("INSERT INTO customer_payment_runs VALUES(7,1,'2026-12','2026-12-21')")
    conn.execute("CREATE TABLE payment_run_service_snapshots_v03(run_id INTEGER, service_id INTEGER)")
    conn.execute("INSERT INTO payment_run_service_snapshots_v03 VALUES(7,1)")
    assert visible()
    conn.execute("UPDATE services SET inactive_from_period='2026-12'")
    assert not visible()
    conn.execute("INSERT INTO services VALUES(2,1,NULL,0,2,1,'','legacy','')")
    assert visible()
    conn.execute("INSERT INTO customer_runtime_v143(customer_id,status) VALUES(1,'inactive')")
    assert not visible()
    conn.close()

if __name__ == '__main__':
    test_payment_board()
