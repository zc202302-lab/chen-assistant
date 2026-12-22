"""Exercise deployed packages with real subprocesses, no production data."""
from unittest.mock import patch
import subprocess
from test_payment_board_rows import test_payment_board
from fastapi import HTTPException
from app import component_runtime as runtime
from app.business_processes import sanitize_image
from app.recipe_print_pdf import recipe_pdf
from business_process_contract import image_bytes


def main():
    root = runtime.RELEASES
    for name in ('customers', 'payments', 'images', 'recipes'):
        assert (root / name).is_symlink()
        assert runtime.component_dir(name).parent == root / 'releases'
    test_payment_board()
    run = subprocess.run
    def diagnostic(*args, **kwargs):
        kwargs['stderr'] = subprocess.PIPE
        result = run(*args, **kwargs)
        assert result.returncode == 0, (result.returncode, result.stderr[-1500:])
        return result
    with patch.object(runtime.subprocess, 'run', side_effect=diagnostic):
        image = sanitize_image(image_bytes())
    assert image[8:12] == b'WEBP' and b'EXIF' not in image
    for data in (b'bad', b'RIFF1234WEBPVP8X1234\x02', b'\x89PNG\r\n\x1a\n0000acTL0000'):
        try:
            sanitize_image(data)
        except HTTPException as exc:
            assert exc.status_code == 400
        else:
            raise AssertionError('Malformed or animated input accepted')
    layout = dict(main_label='原料', main_slots=['白砂糖'] + ['']*8,
                  ingredient_groups=[], print_steps=[dict(title='起锅', method='加热', principle='')])
    pdf = recipe_pdf('测试', layout)
    assert pdf.startswith(b'%PDF-')
    with patch.object(runtime, 'component_dir', side_effect=lambda n: root / 'missing' if n == 'images' else (root / n).resolve()):
        try:
            sanitize_image(image_bytes())
        except HTTPException as exc:
            assert exc.status_code == 503
        else:
            raise AssertionError('Missing worker was not isolated')
        test_payment_board()
        assert recipe_pdf('故障隔离', layout).startswith(b'%PDF-')
    print('Published modules and missing-image-worker isolation passed')


if __name__ == '__main__':
    main()
