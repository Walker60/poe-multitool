"""The app's version. Release builds get `_version.py` written from the git tag (see
.github/workflows/release.yml); a source checkout reports a dev version."""
from __future__ import annotations

try:
    from ._version import __version__
except ImportError:
    __version__ = "0.0.0+dev"
