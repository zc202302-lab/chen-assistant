"""Normalize optional platform identity fields without guessing missing names."""
def record_identity(detail):
    def name(*keys):
        for key in keys:
            value=detail.get(key)
            if isinstance(value,str) and value.strip():return value.strip()
        return ''
    return {'organization':name('orgName','organizationName','organizationFullName','orgFullName','belongOrgName'),
            'store':name('deptName','storeName','shopName','stationDeptName','businessHallName')}


def saved_identity(row):
    from pathlib import Path
    import json
    identity=dict(row.get('record_metadata') or {})
    if row.get('report'):
        path=Path(row['report']).parent.parent/'记录信息.json'
        try:
            data=json.loads(path.read_text(encoding='utf-8'))
            if data.get('record')==row.get('record'):identity={**data.get('record_metadata',{}),**identity}
        except (OSError,ValueError):pass
    return identity
