# pylint: disable=missing-class-docstring,missing-function-docstring
"""Runs the Milestone 7.3.1 independent numerical reconstruction as a regression gate.

The script (tests/validation/m7_3_1_reconstruction.py) re-derives the key quantities with hand-written
formulas and asserts the production results match within tolerance. Running it here keeps the
independent reconstruction enforced by the suite.
"""

from __future__ import annotations

import runpy
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "tests" / "validation" / "m7_3_1_reconstruction.py"


class ReconstructionScriptTests(unittest.TestCase):
    def test_reconstruction_passes(self):
        self.assertTrue(SCRIPT.is_file(), f"missing reconstruction script: {SCRIPT}")
        module = runpy.run_path(str(SCRIPT), run_name="reconstruction")
        exit_code = module["main"]()
        failed = [name for name, ok, _detail in module["RESULTS"] if not ok]
        self.assertEqual(exit_code, 0, f"independent reconstruction failed: {failed}")
        self.assertTrue(module["RESULTS"])


if __name__ == "__main__":
    unittest.main()
