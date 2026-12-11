import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


def bash_executable():
    binary=shutil.which('bash')
    if binary:return binary
    git=shutil.which('git')
    if git:
        candidate=Path(git).parent.parent/'bin/bash.exe'
        if candidate.exists():return str(candidate)
    return None


class DeploymentDispatchTests(unittest.TestCase):
    def test_legacy_bridge_never_classifies_main_app_changes_as_quality_only(self):
        bash=bash_executable()
        if not bash:self.skipTest('Bash is required; Linux CI always runs this check.')
        helper=Path(__file__).resolve().parents[1]/'deploy/legacy-dispatch.sh'
        cases=[(['quality_inspection/static/filter-picker.js','deploy.sh'],True),
            (['quality_inspection/web.py','docs/AI_HANDOFF.md'],True),
            (['quality_inspection/web.py','app/main.py'],False),
            (['quality_inspection/web.py','requirements.txt'],False),
            (['quality_inspection/web.py','storage_node/app.py'],False),
            (['deploy.sh'],False),([],False)]
        with tempfile.TemporaryDirectory() as temporary:
            changes=Path(temporary)/'changes.txt'
            for names,expected in cases:
                with self.subTest(names=names):
                    changes.write_bytes(('\n'.join(names)+'\n' if names else '').encode())
                    result=subprocess.run([bash,'-c','source "$1"; quality_only_changes "$2"','test',helper.as_posix(),changes.as_posix()],capture_output=True)
                    self.assertEqual(result.returncode==0,expected,result.stderr.decode(errors='replace'))


if __name__=='__main__':unittest.main()
