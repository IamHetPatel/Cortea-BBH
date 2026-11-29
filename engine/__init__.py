import sys

if sys.version_info < (3, 11):
    raise RuntimeError(f"the engine needs Python 3.11 or newer; this is {sys.version.split()[0]} "
                       f"at {sys.executable}. Run it with python3.11+ (e.g. python3.12).")
