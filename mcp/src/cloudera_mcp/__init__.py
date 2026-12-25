"""Multi-user MCP server for Cloudera (Impala, Ranger, Atlas, Semantic Search): every call runs as the user who asked."""
from importlib.metadata import PackageNotFoundError, version

# The version is written in one place, pyproject.toml; what is installed says which one this is.
try:
    __version__ = version("cloudera-mcp")
except PackageNotFoundError:  # run from a source folder that was never installed
    __version__ = "0.0.0"
