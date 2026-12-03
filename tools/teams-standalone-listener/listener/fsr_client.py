"""Loading the pyfsr client for the SOAR manual-input resume.

NEVER raw HTTP against FortiSOAR: the resume goes through
``client.manual_input.resume(...)`` (pyfsr's high-level surface, which pins
the exact ``wfinput_resume`` shape and the 180s no-retry timeout).

pyfsr comes from PyPI (``pip install pyfsr``). Point ``PYFSR_SRC`` at a
pyfsr source tree to use an uninstalled checkout instead.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def import_pyfsr():
    """Import pyfsr, or the checkout named by ``PYFSR_SRC``."""
    try:
        import pyfsr  # noqa: PLC0415
        return pyfsr
    except ImportError:
        pass
    src = os.environ.get("PYFSR_SRC", "")
    if src and Path(src).is_dir():
        sys.path.insert(0, src)
        try:
            import pyfsr  # noqa: PLC0415
            return pyfsr
        except ImportError:
            sys.path.remove(src)
    raise ImportError(
        "pyfsr is not importable: pip install pyfsr, or point PYFSR_SRC "
        "at a pyfsr source tree"
    )


def make_fsr_client(instance: str | None = None):
    """Build a FortiSOAR client from the instance registry (alias-based, per
    repo convention: ~/.pyfsr/instances.toml, never inline creds)."""
    pyfsr = import_pyfsr()
    registry = pyfsr.instances.InstanceRegistry.load()
    return registry.client(instance)
