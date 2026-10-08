"""Test configuration. Toga's dummy backend is selected before toga is imported anywhere."""

import os

os.environ.setdefault("TOGA_BACKEND", "toga_dummy")
