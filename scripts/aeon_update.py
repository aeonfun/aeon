#!/usr/bin/env python3
"""Permanent shim (Diel Cloud rename): the update engine is scripts/diel_cloud_update.py.
An old aeon-update skill still calls this path, so it runs the new script with the
same argv and asks for the old AEON_UPDATE_* status names that skill reads."""
import os, sys  # noqa: E401
os.environ.setdefault("DIELCLOUD_UPDATE_LEGACY_STATUS", "1")
os.execvp(sys.executable, [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "diel_cloud_update.py"), *sys.argv[1:]])
