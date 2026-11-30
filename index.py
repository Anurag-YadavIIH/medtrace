"""Vercel entrypoint. Vercel serves the ``app`` object defined here.

Settings come from environment variables; see README "Live on Vercel".
"""

import sys
from pathlib import Path

# The package lives in src/; make it importable whether or not Vercel installs it.
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from medtrace.main import create_app

app = create_app()
