"""Overfitting guard: no practice culprit, decoy, person id or counterparty may appear in engine/ or backend/.

Rules must describe mechanisms (an account first used for someone's payroll), never practice cases
(a named person or supplier). The names come from eval/practice_answers.json, which only eval/ reads.
"""
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def practice_strings() -> set:
    data = json.loads((ROOT / "eval" / "practice_answers.json").read_text(encoding="utf-8"))
    out = set()
    for group in ("culprits", "innocent_decoys"):
        for pid, info in data[group].items():
            out.add(pid)
            out.update(part for part in info["name"].split() if len(part) > 2)   # surnames and first names
            if info.get("counterparty"):
                out.add(info["counterparty"].split()[0])                            # e.g. "Lormont"
    return out


class NoPracticeStringsTest(unittest.TestCase):
    def test_engine_source_names_no_practice_case(self) -> None:
        words = practice_strings()
        self.assertTrue(words)
        pattern = re.compile(r"\b(" + "|".join(re.escape(w) for w in sorted(words)) + r")\b")
        hits = []
        for path in sorted([*(ROOT / "engine").glob("*.py"), *(ROOT / "backend").glob("*.py")]):
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for m in pattern.finditer(line):
                    hits.append(f"{path.parent.name}/{path.name}:{n}: {m.group(1)}")
        self.assertEqual(hits, [], "practice strings in engine/ or backend/ (write the rule as a mechanism):\n" + "\n".join(hits))


if __name__ == "__main__":
    unittest.main()
