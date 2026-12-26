"""项目级验收：当前入库交付必须通过严格自检。"""

import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class ProjectValidationTests(unittest.TestCase):
    def test_current_project_passes_strict_validation(self):
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "scripts.validate", "--strict"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        self.assertEqual(
            proc.returncode,
            0,
            msg=f"validate --strict 失败：\n{proc.stdout[-2500:]}\n{proc.stderr[-1500:]}",
        )
        self.assertIn("失败 0 项，警告 0 项", proc.stdout)


if __name__ == "__main__":
    unittest.main()
