# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""tests/conftest.py gives each test folder its own sys.path and repository modules."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT_CONFTEST = Path(__file__).resolve().parents[1] / "conftest.py"
ENGINE = ROOT_CONFTEST.parents[1] / "skills" / "mechanistic-diagram" / "engine"


def test_import_state_stays_in_its_folder(request):
    root = next(p for p in request.config.pluginmanager.get_plugins()
                if getattr(p, "__file__", None) == str(ROOT_CONFTEST))
    here, path, ltcore = root._area, sys.path[:], sys.modules["ltcore"]
    try:
        root._enter("another-folder")
        sys.path.insert(0, str(ENGINE))
        import textrules  # noqa: F401,PLC0415
        assert sys.modules["ltcore"] is not ltcore
        root._enter(here)
        assert sys.path == path and "textrules" not in sys.modules
        assert sys.modules["ltcore"] is ltcore
        root._enter("another-folder")
        assert sys.path[0] == str(ENGINE) and sys.modules["textrules"] is textrules
    finally:
        root._enter(here)
