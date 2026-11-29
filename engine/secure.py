"""Run the engine API under Aikido Zen (in-app firewall), the Aikido partner integration.

Run:   python3 -m engine.secure <dataset> [--port 8800] [--live] ...   (same arguments as engine.api)
Needs: pip install "aikido_zen>=1.2.38"   (optional dependency, AGPL; see pyproject.toml [security])

Zen must load before the modules it watches (sqlite3, http.client, os, ...), so this module imports
nothing from the engine until aikido_zen.protect() has run. AIKIDO_TOKEN comes from the environment,
else from <repo>/.env; without it Zen runs locally and reports nothing. AIKIDO_BLOCK=true turns on
blocking (the default only detects).

What Zen covers here: it instruments sqlite3 and outbound HTTP (the Cortea API and Gemini calls) and,
with a token, reports to the Aikido dashboard. Request-level attack detection needs a framework Zen
supports (Flask, Django, FastAPI/Starlette, Quart); engine.api uses the standard library's
http.server, so its own guards still do that job: parameterised SQL, documents served only from the
documents folder, localhost-only CORS, and no POST to Cortea without --live.
"""
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
ZEN_VARS = ("AIKIDO_TOKEN", "AIKIDO_BLOCK", "AIKIDO_DEBUG")


def load_aikido_env(env_file: pathlib.Path = ROOT / ".env") -> list:
    """Copy AIKIDO_* settings from .env into the environment when not already set; return the names set."""
    found = []
    try:
        lines = env_file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return found
    for line in lines:
        name, sep, value = line.strip().partition("=")
        name, value = name.strip(), value.strip().strip("'\"")
        if sep and name in ZEN_VARS and value and not os.environ.get(name):
            os.environ[name] = value
            found.append(name)
    return found


def start_zen() -> str:
    """Start Aikido Zen; return a one-line status. Raises ImportError when aikido_zen is not installed."""
    load_aikido_env()
    import aikido_zen  # noqa: E402  (must run before the engine imports sqlite3 and http.client)
    aikido_zen.protect()
    mode = "blocking" if os.environ.get("AIKIDO_BLOCK", "").lower() == "true" else "detect only"
    report = "reporting to the Aikido dashboard" if os.environ.get("AIKIDO_TOKEN") else "local only (no AIKIDO_TOKEN)"
    return f"Aikido Zen on: {mode}, {report}"


def main(argv=None) -> int:
    try:
        status = start_zen()
    except ImportError:
        print('error: aikido_zen is not installed. Run: pip install "aikido_zen>=1.2.38"  '
              "(or start the API without Zen: python3 -m engine.api ...)", file=sys.stderr)
        return 1
    print(status, file=sys.stderr)
    from engine import api  # noqa: E402  (imported after protect() on purpose)
    return api.main(sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    sys.exit(main())
