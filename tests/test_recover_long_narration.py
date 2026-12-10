"""Recovery-script entrypoint regression tests; never call Gemini or consume credits."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]


class RecoveryEntrypointTests(unittest.TestCase):
    def test_direct_script_imports_sibling_tts_module_before_key_gate(self):
        env = os.environ.copy()
        env.pop("GEMINI_API_KEY", None)
        result = subprocess.run(
            [sys.executable, "scripts/recover_long_narration.py"],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        combined = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("GEMINI_API_KEY is missing", combined)
        self.assertNotIn("ModuleNotFoundError", combined)
        self.assertNotIn("No module named 'scripts'", combined)


if __name__ == "__main__":
    unittest.main()
