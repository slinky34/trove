"""The throwaway server, with Trove's web pages when TROVE_TEST_WEB or web/dist holds a build of them."""
import os
from pathlib import Path

import trove.main as main

main.STATIC_DIR = Path(os.environ.get("TROVE_TEST_WEB") or Path(__file__).resolve().parents[2] / "web/dist")
app = main.create_app()
