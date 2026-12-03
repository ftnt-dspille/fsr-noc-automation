"""The pyfsr loader resolves the package without installing anything here."""

from __future__ import annotations

import pytest

from listener.fsr_client import import_pyfsr


def test_pyfsr_imports_via_installed_package_or_source_fallback():
    try:
        pyfsr = import_pyfsr()
    except ImportError:
        pytest.skip("pyfsr neither installed nor present at its source path")
    # The surfaces the listener relies on must exist.
    assert hasattr(pyfsr, "FortiSOAR")
    from pyfsr.instances import InstanceRegistry  # alias registry client factory

    assert hasattr(InstanceRegistry, "load")


def test_resume_surface_exists_on_the_client_class():
    pyfsr = import_pyfsr()
    from pyfsr.api.manual_input import ManualInputAPI

    # The exact documented call shape: client.manual_input.resume(workflow_id=...)
    assert hasattr(ManualInputAPI, "resume")
