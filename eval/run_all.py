"""Run every overfitting and false-accusation check; exit 1 if any fails.

Run:  .venv/bin/python eval/run_all.py   (about a minute; no network, the real database is never written)
"""
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ENGINE_TESTS = [
    "tests.test_api",
    "tests.test_detect_docs",
    "tests.test_detect_free",
    "tests.test_detect_more",
    "tests.test_docparse",
    "tests.test_evidence",
    "tests.test_kg",
    "tests.test_llm",
    "tests.test_load",
    "tests.test_no_practice_strings",
    "tests.test_planner",
    "tests.test_secure",
    "tests.test_ui_api",
]
CHECKS = [
    ("unit tests (incl. no practice strings in engine/)", [sys.executable, "-m", "unittest", "-q", *ENGINE_TESTS],
     HERE.parent),
    ("planted innocents (synthetic, no practice data)", [sys.executable, str(HERE / "planted_innocents.py")], HERE),
    ("practice scoreboard", [sys.executable, str(HERE / "check_practice.py")], HERE),
    ("label wording robustness", [sys.executable, str(HERE / "check_labels.py")], HERE),
    ("backend safety rules (accusation gate, 3-entry cap, kill switch; needs .venv)",
     [sys.executable, "-m", "unittest", "-q", "tests.test_server_gate"], HERE.parent),
]


def main() -> int:
    failed = []
    for title, cmd, cwd in CHECKS:
        print(f"\n=== {title}")
        if subprocess.run(cmd, cwd=cwd).returncode != 0:
            failed.append(title)
    print("\n" + ("FAILED: " + "; ".join(failed) if failed else "ALL CHECKS PASSED"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
