"""The old name of start_values.py (renamed 9 Dec 2026, refactor step 2); kept so older ci_run.json files and commands still run."""
import sys

from . import start_values as _new

if __name__ == '__main__':
    _new.main()
else:
    sys.modules[__name__] = _new
