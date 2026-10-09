import os
import sys
import tempfile
import threading
from pathlib import Path

import pytest


def run_tests():
    project_path = Path(__file__).parent.parent
    os.chdir(project_path)

    args = sys.argv[1:]
    if len(args) == 0:
        args = ["tests"]

    returncode = pytest.main(
        [
            "-vv",
            "--color=no",
            "-o",
            f"cache_dir={tempfile.gettempdir()}/.pytest_cache",
            # The phone bundles no pyproject.toml, so the suite's mode travels here.
            "-o",
            "asyncio_mode=auto",
            *args,
        ]
    )

    print(f">>>>>>>>>> EXIT {returncode} <<<<<<<<<<")


def main():
    if hasattr(sys, "getandroidapilevel"):
        # Briefcase runs this module inside the activity's onCreate. Pytest must
        # not hold the main thread: Bluetooth scan results and broadcasts are
        # posted to it and would never arrive. The thread prints the exit marker.
        threading.Thread(target=run_tests, name="pytest").start()
    else:
        run_tests()


if __name__ == "__main__":
    main()
