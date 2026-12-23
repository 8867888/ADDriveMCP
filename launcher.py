"""Folder-name-independent server launcher.

The package must be importable as ``ADDriveMCP``. When the repository is
downloaded as a ZIP, the folder is usually named ``ADDriveMCP-main``
instead, which breaks ``python -m ADDriveMCP.core.server``. This launcher
registers its own directory as the ``ADDriveMCP`` package (whatever the
folder is actually called) and then starts the server, so ``start.bat``
works from any extracted folder name. Transport selection (stdio / HTTP)
is handled by ``server.main()`` via environment variables.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def _alias_package(root: Path) -> None:
    if "ADDriveMCP" in sys.modules:
        return
    spec = importlib.util.spec_from_file_location(
        "ADDriveMCP",
        root / "__init__.py",
        submodule_search_locations=[str(root)],
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load ADDriveMCP package from {root}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["ADDriveMCP"] = module
    spec.loader.exec_module(module)


if __name__ == "__main__":
    _alias_package(Path(__file__).resolve().parent)
    from ADDriveMCP.core.server import main

    main()
