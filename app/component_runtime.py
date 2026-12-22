"""Versioned in-process domain policies and isolated binary renderers."""
from functools import lru_cache
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import os
import subprocess
import sys
from threading import BoundedSemaphore

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
RELEASES = ROOT / '.venv' / 'chen-components'
_LIMITS = {'images': BoundedSemaphore(2), 'recipes': BoundedSemaphore(2)}


def component_dir(name):
    if name not in ('customers', 'payments', 'images', 'recipes'):
        raise ValueError('Unknown component')
    link = RELEASES / name
    if link.is_symlink():
        return link.resolve(strict=True)
    return ROOT / 'app' / 'components' / name


@lru_cache(maxsize=12)
def _load(path):
    spec = spec_from_file_location('chen_' + path.parent.name, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    if module.API != 1:
        raise RuntimeError('Unsupported component interface')
    return module


def domain(name):
    if name not in ('customers', 'payments'):
        raise ValueError('Not a domain module')
    return _load(component_dir(name) / 'policy.py')


def render(name, data):
    slot = _LIMITS[name]
    if not slot.acquire(blocking=False):
        raise HTTPException(503, '处理任务较多，请稍后重试')
    try:
        folder = component_dir(name)
        python = Path(sys.executable) if folder.parent == ROOT / 'app/components' else folder / 'env/bin/python'
        env = {'PATH': '/usr/bin:/bin', 'VIPS_CONCURRENCY': '2', 'LANG': 'C.UTF-8'}
        # setup-python installs libpython outside the system loader's search path.
        if sys.platform.startswith('linux'):
            env['LD_LIBRARY_PATH'] = str(Path(sys.base_prefix) / 'lib')
        elif sys.platform == 'win32':
            env['SYSTEMROOT'] = os.environ['SYSTEMROOT']
        proc = subprocess.run(
            [str(python), '-I', '-B', str(folder / 'worker.py')],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=env,
            cwd=folder, timeout=25, check=False,
        )
        if name == 'images' and proc.returncode == 42:
            raise HTTPException(400, '请上传不超过1600万像素的静态 PNG、JPEG 或 WebP 图片')
        result = proc.stdout
        valid = (result.startswith(b'%PDF-') if name == 'recipes' else
                 result.startswith(b'RIFF') and result[8:12] == b'WEBP')
        if proc.returncode or not valid:
            raise HTTPException(503, '处理模块暂不可用，请稍后重试')
        return result
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HTTPException(503, '处理模块暂不可用，请稍后重试') from exc
    finally:
        slot.release()
