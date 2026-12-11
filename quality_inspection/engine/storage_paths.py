"""Single directory contract for client configuration and generated files."""
from pathlib import Path
import os

ROOT = Path(os.environ['QI_AGENT_DATA_ROOT']).resolve()
CONFIG = ROOT / 'config'
RUNTIME = ROOT / 'runtime'
LOGS = RUNTIME / 'logs'
TEMP = RUNTIME / 'temp'
STATE = RUNTIME / 'state'
RESULTS = ROOT / 'outputs' / '批量质检'

def ensure_layout():
    for directory in (CONFIG, LOGS, TEMP, STATE, RESULTS):
        directory.mkdir(parents=True, exist_ok=True)

ensure_layout()
