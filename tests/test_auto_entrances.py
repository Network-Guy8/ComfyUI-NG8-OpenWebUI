"""Run with python tests/test_auto_entrances.py without loading ComfyUI."""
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


class AutoEntrances(unittest.TestCase):
    def test_entrances(self):
        cues = [
            "Moving through a frosted windowpane, the scene enters a Victorian parlor.",
            "The camera drifts through a swinging kitchen door into a 1940s American home.",
            "Passing behind a colorful tinsel garland, the scene shifts to a 1980s American living room.",
            "The camera glides through a modern glass sliding door into a contemporary, minimalist home.",
            "Pushing through a translucent holographic partition, the scene enters a realistic near-future home.",
        ]
        for i, cue in enumerate(cues):
            start = 30 + 6*i
            result = render(f"{start}s: {cue} || Interior\n{start+4}s: Hold || NONE")
            self.assertIn(f"{start+1.5}s: Interior", result)
            self.assertNotIn("||", result)

    def test_exclusions(self):
        for row in [
            "30s: NG8 walks through a door into a room. || Room",
            "30s: The camera moves through a door into a room over 4 seconds. || Room",
            "30s: The camera moves through a door into a room. || NONE",
            "30s: The camera moves through a door into a room. || camera pans",
            "[30s-34s] The camera moves through a door into a room. || Room",
            "30s: The camera tracks behind Hamish as he walks. || Forest",
        ]:
            self.assertNotIn("TRANSITION", _ng8_safe_states(row))

    def test_manifest(self):
        row = "30s: The camera moves through a door into a room. || Room || TRANSITION"
        self.assertEqual(_ng8_safe_states(row), row)


if __name__ == "__main__":
    unittest.main()
