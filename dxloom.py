"""Launch the DxLoom studio from the repository root."""
from pathlib import Path
import runpy
import sys

if __name__ == "__main__":
    studio = Path(__file__).resolve().parent / "studio"
    sys.path.insert(0, str(studio))
    runpy.run_path(str(studio / "server.py"), run_name="__main__")
