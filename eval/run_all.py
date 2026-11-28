"""Run every overfitting and false-accusation check; exit 1 if any fails.

Run:  python3 eval/run_all.py          (about a minute; no network, the real database is never written)
"""
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
CHECKS = [
    ("unit tests (incl. no practice strings in engine/)", [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"],
     HERE.parent),
    ("planted innocents (synthetic, no practice data)", [sys.executable, str(HERE / "planted_innocents.py")], HERE),
    ("practice scoreboard", [sys.executable, str(HERE / "check_practice.py")], HERE),
    ("label wording robustness", [sys.executable, str(HERE / "check_labels.py")], HERE),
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
