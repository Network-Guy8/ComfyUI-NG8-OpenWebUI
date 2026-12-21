"""Run with python tests/test_transitions.py without loading ComfyUI."""
import ast
from pathlib import Path
import re
import unittest

source = (Path(__file__).resolve().parents[1] / "__init__.py").read_text(encoding="utf-8")
module = ast.parse(source)
module.body = [f for f in module.body if isinstance(f, ast.FunctionDef)
               and f.name in {"_ng8_transition_state", "_ng8_safe_states", "_ng8_persist"}]
exec(compile(module, "__init__.py", "exec"))


def render(schedule):
    return _ng8_persist(_ng8_safe_states(schedule), 1450, 192, 136, 60)


class Transitions(unittest.TestCase):
    def test_christmas(self):
        result = render("30s: Reveal || Victorian || TRANSITION\n"
                        "36s: Door || 1940s || TRANSITION\n"
                        "42s: Turn || 1980s || TRANSITION\n48s: Next || NONE")
        self.assertEqual(result.splitlines(), [
            "30s: Reveal", "31.5s: Victorian", "35.625s: Victorian",
            "36s: Door", "37.5s: 1940s", "41.2917s: 1940s",
            "42s: Turn", "43.5s: 1980s", "46.9584s: 1980s", "48s: Next"])

    def test_early_boundary(self):
        self.assertEqual(render("24s: Reveal || Room || TRANSITION\n30s: Next"),
                         "24s: Reveal\n24.2917s: Room\n30s: Next")

    def test_short(self):
        self.assertEqual(render("30s: Door || Room || TRANSITION\n31s: Next"),
                         "30s: Door\n31s: Next")

    def test_legacy(self):
        self.assertEqual(render('30s: Walk || Forest\n36s: Say "hello" || NONE'),
                         '30s: Walk\n35.625s: Forest\n36s: Say "hello"')

    def test_range(self):
        self.assertEqual(render("[30s-34s] Door || Room || transition"),
                         "[30s-31.5s] Door\n[31.5s-34.0s] Room")

    def test_unsafe(self):
        for state in ('camera moves', 'waves', '"hello"', 'NONE', 'Room || bad'):
            self.assertEqual(render(f"30s: Move || {state} || TRANSITION"), "30s: Move")


if __name__ == "__main__":
    unittest.main()
