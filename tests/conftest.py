import os
import sys
from pathlib import Path

# tests run from repo root; make package imports resolve without needing pip-install
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# default to the files backend so no test ever talks to sheets
os.environ.setdefault("BACKEND_PROVIDER", "files")
