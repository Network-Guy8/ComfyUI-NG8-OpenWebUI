import ast
from pathlib import Path
import re
import unittest

source = (Path(__file__).resolve().parents[1] / "__init__.py").read_text(encoding="utf-8")
module = ast.parse(source)
module.body = [f for f in module.body if isinstance(f, ast.FunctionDef)
               and f.name in {"_ng8_era_plan", "_ng8_era_schedule"}]
exec(compile(module, "__init__.py", "exec"))

PROMPT = ("Duration: 60 seconds. A journey through two thousand years of human history. "
          "Begin with the birth of Jesus in Bethlehem beneath a brilliant Christmas star. "
          "Progress chronologically through Roman, medieval, Renaissance, seventeenth-century, "
          "Victorian, 1940s, 1980s, present-day and near-future Christmas celebrations. "
          "End with the camera gently tilting upward toward the same Christmas star.")


class EraPlan(unittest.TestCase):
    def test_christmas(self):
        plan = _ng8_era_plan(PROMPT, 60)
        self.assertEqual(len(plan), 11)
        self.assertEqual(plan[5], ("29s:", "Victorian"))
        self.assertEqual(plan[9][0], "52.2083s:")
        self.assertEqual(plan[10][0], "58s:")

    def test_other_eras(self):
        plan = _ng8_era_plan("Eras: ancient, medieval, modern.", 30)
        self.assertEqual([t for t, _ in plan], ["0s:", "10s:", "20s:"])

    def test_no_override(self):
        for text in ("Hamish walks through a forest.", PROMPT + " Hold for 5 seconds."):
            self.assertEqual(_ng8_era_plan(text, 60), [])
        self.assertEqual(_ng8_era_plan(PROMPT, 8), [])

    def test_preserve_state(self):
        plan = _ng8_era_plan("Eras: ancient, medieval, modern.", 30)
        cues = "0s: [Shot 1] Start || A\n2s: Enter || B || TRANSITION\n5s: End || C"
        self.assertIn("10s: Enter || B || TRANSITION", _ng8_era_schedule(cues, plan))
        with self.assertRaises(ValueError):
            _ng8_era_schedule(cues + "\n6s: Extra", plan)


if __name__ == "__main__":
    unittest.main()
