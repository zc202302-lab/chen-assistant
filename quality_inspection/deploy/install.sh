#!/usr/bin/env bash
set -Eeuo pipefail
SOURCE="$(cd "$(dirname "$0")/.." && pwd)"
INSTALL=/opt/chen-quality-inspection
DATA=/var/lib/chen-quality-inspection
SERVICE=chen-quality-inspection
[[ "$(id -u)" == 0 ]] || { echo 'Independent quality installation requires root.' >&2; exit 1; }
command -v python3 >/dev/null
PYTHON="${QI_PYTHON:-python3}"
if [[ -x /opt/chen-assistant/.venv/bin/python ]]; then PYTHON=/opt/chen-assistant/.venv/bin/python; fi
"$PYTHON" -c 'import sys; assert sys.version_info >= (3,11), "Quality service requires Python 3.11+"'
id chenquality >/dev/null 2>&1 || useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin chenquality
install -d -m 0750 -o chenquality -g chenquality "$DATA"
install -d -m 0750 -o root -g chenquality "$INSTALL" "$INSTALL/quality_inspection"
# Source files and dependencies are separate from the main application's venv.
"$PYTHON" - "$SOURCE" "$INSTALL/quality_inspection" <<'PY'
import shutil,sys
from pathlib import Path
source,target=map(Path,sys.argv[1:])
for name in ['__init__.py','asgi.py','store.py','web.py','requirements.txt','agent.py','agent-requirements.txt']:
    shutil.copy2(source/name,target/name)
for file in source.glob('*.cmd'):shutil.copy2(file,target/file.name)
for name in ['templates','static','engine']:
    shutil.copytree(source/name,target/name,dirs_exist_ok=True)
PY
[[ -x "$INSTALL/venv/bin/python" ]] || "$PYTHON" -m venv "$INSTALL/venv"
NEEDED="$(sha256sum "$SOURCE/requirements.txt" | cut -d' ' -f1)"
if [[ ! -f "$INSTALL/requirements.sha256" || "$(cat "$INSTALL/requirements.sha256")" != "$NEEDED" ]]; then
  "$INSTALL/venv/bin/python" -m pip install --disable-pip-version-check -r "$SOURCE/requirements.txt"
  printf '%s\n' "$NEEDED" > "$INSTALL/requirements.sha256"
fi
chown -R root:chenquality "$INSTALL/quality_inspection"
chmod -R g+rX,o-rwx "$INSTALL/quality_inspection"
cat > /etc/systemd/system/chen-quality-inspection.service <<'UNIT'
[Unit]
Description=Independent quality inspection module
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=chenquality
Group=chenquality
WorkingDirectory=/opt/chen-quality-inspection
Environment=QI_DATA_ROOT=/var/lib/chen-quality-inspection
Environment=PYTHONUNBUFFERED=1
ExecStart=/opt/chen-quality-inspection/venv/bin/python -m uvicorn quality_inspection.asgi:app --host 127.0.0.1 --port 8121 --workers 1
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/var/lib/chen-quality-inspection
UMask=0077
MemoryMax=450M
CPUQuota=50%
TasksMax=64

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
BOOTSTRAP_HASH="$(tr -d '\r\n' < "$SOURCE/deploy/bootstrap.sha256")"
[[ "$BOOTSTRAP_HASH" =~ ^[0-9a-f]{64}$ ]] || { echo 'Invalid setup hash.' >&2; exit 1; }
install -d -m 0755 /etc/systemd/system/chen-quality-inspection.service.d
printf '[Service]\nEnvironment=QI_SETUP_HASH=%s\n' "$BOOTSTRAP_HASH" > /etc/systemd/system/chen-quality-inspection.service.d/bootstrap.conf
systemctl daemon-reload
systemctl enable chen-quality-inspection >/dev/null
systemctl restart chen-quality-inspection
for _ in $(seq 1 30); do
  if curl -fsS --max-time 2 http://127.0.0.1:8121/quality-inspection/health >/dev/null; then
    DISPATCH_SOURCE="$SOURCE/../scripts/auto_deploy_main.sh"
    if [[ -f /usr/local/sbin/chen-assistant-auto-deploy && -f "$DISPATCH_SOURCE" ]]; then
      # Replace atomically: a currently running shell keeps its old file handle.
      DISPATCH_TEMP="$(mktemp /usr/local/sbin/.chen-quality-dispatch.XXXXXX)"
      install -m 0755 "$DISPATCH_SOURCE" "$DISPATCH_TEMP"
      mv -f "$DISPATCH_TEMP" /usr/local/sbin/chen-assistant-auto-deploy
    fi
    echo 'Independent quality service verified. Setup code is in its private keys/setup-code file.'
    exit 0
  fi
  sleep 1
done
echo 'Quality service startup failed. Main application remains independent.' >&2
exit 1
