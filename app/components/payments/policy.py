"""Payment membership for both customer detail and the board."""
from app.payment_schedule import explicit_due, prepared_service_ids, readable_date, stored_schedule_mode
from app.payment_v02 import add_periods, service_active_in_period, service_interval_months

API = 1


def _natural_due(service, period: str) -> bool:
    override = explicit_due(service, period)
    if override is not None:
        return override
    months = service_interval_months(service)
    if not months or months < 1:
        return False
    if months == 1:
        return True
    next_period = (service['next_payment_period'] or '').strip() if 'next_payment_period' in service.keys() else ''
    if next_period:
        return period >= next_period
    last = (service['last_payment_date'] or '').strip()
    parsed_last = readable_date(last)
    if parsed_last:
        return period >= add_periods(parsed_last.strftime('%Y-%m'), months)
    return True


def _service_due(service, runtime, period: str) -> bool:
    if runtime.get('status') != 'active':
        return False
    if not service_active_in_period(service, period):
        return False
    if stored_schedule_mode(service) == 'specified':
        return _natural_due(service, period)
    deferred = (runtime.get('deferred_until_period') or '').strip()
    if deferred and period < deferred:
        return False
    return _natural_due(service, period)


def _payment_services_for_period(conn, customer_id: int, period: str, runtime_map):
    """Select workspace rows without creating or confirming payment entries."""
    rows = conn.execute(
        '''SELECT s.*, g.name invoice_group_name
           FROM services s
           LEFT JOIN invoice_groups g ON g.id=s.invoice_group_id
           WHERE s.customer_id=?
           ORDER BY CASE WHEN COALESCE(s.sort_order,0)>0 THEN s.sort_order ELSE 100000000+s.id END,
                    s.source_row,s.id''',
        (customer_id,),
    ).fetchall()
    runtime = runtime_map(conn, [s['id'] for s in rows])
    # Keep the completed month's ledger visible for review and rollback, even
    # after renewal has advanced the reminder date. Future months remain gated.
    prepared_ids = prepared_service_ids(conn, customer_id, period)
    paid_ids = set()
    run = conn.execute('SELECT id,paid_at FROM customer_payment_runs WHERE customer_id=? AND period=?', (customer_id, period)).fetchone()
    if run and run['paid_at']:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='payment_run_service_snapshots_v03'").fetchone():
            paid_ids = {row['service_id'] for row in conn.execute('SELECT service_id FROM payment_run_service_snapshots_v03 WHERE run_id=?', (run['id'],))}
        if not paid_ids:
            paid_ids = {row['service_id'] for row in conn.execute('SELECT service_id FROM payment_entries WHERE period=? AND service_id IN (SELECT id FROM services WHERE customer_id=?)', (period, customer_id))}
    retained = paid_ids | prepared_ids
    for service in rows:
        paid_visible = service['id'] in retained and runtime[service['id']]['status'] == 'active' and service_active_in_period(service, period)
        if not paid_visible and not _service_due(service, runtime[service['id']], period):
            continue
        yield service


