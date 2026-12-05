"""blast-radius: the security blast radius of Salesforce Agentforce agents.

Not affiliated with or endorsed by Salesforce, Inc. See docs/ARCHITECTURE.md.
"""

from importlib.metadata import PackageNotFoundError, version

# The one source of truth is pyproject.toml; this reads it from the installed package.
# Run from a source tree that isn't installed, the version is unknown, not an error.
try:
    __version__ = version("blast-radius")
except PackageNotFoundError:
    __version__ = "0+unknown"
