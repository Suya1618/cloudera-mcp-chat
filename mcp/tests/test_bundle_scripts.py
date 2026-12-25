"""The two scripts of the offline install bundle. Making a bundle needs Docker and a network, so it is not done
here; what is kept is that the scripts parse, explain themselves, and that the installer refuses what it must
refuse before it changes anything: a folder that is no bundle, another Python, a file that was altered."""
from __future__ import annotations

import hashlib
import os
import platform
import subprocess
import sys
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[1] / "deploy"
SCRIPTS = ("make-bundle.sh", "install-bundle.sh")
THIS_PYTHON = "%d.%d" % sys.version_info[:2]


def run(script: Path, *arguments: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(script), *arguments], capture_output=True, text=True, timeout=60)


def bundle(tmp_path: Path, python: str = THIS_PYTHON, arch: str | None = None) -> Path:
    """A folder shaped like an unpacked bundle, with no packages in it."""
    app = tmp_path / "home" / "app"
    (app / "mcp" / "deploy").mkdir(parents=True)
    (app / "wheels").mkdir()
    for name in ("install-bundle.sh", "cloudera-mcp.env.example"):
        (app / "mcp" / "deploy" / name).write_bytes((DEPLOY / name).read_bytes())
    (app / "BUILD-INFO").write_text(f"name=test-bundle\nversion=0.0.0\npython={python}\narch={arch or platform.machine()}\n")
    lines = [f"{hashlib.sha256(path.read_bytes()).hexdigest()}  ./{path.relative_to(app)}\n"
             for path in sorted(app.rglob("*")) if path.is_file()]
    (app / "SHA256SUMS").write_text("".join(lines))
    return app


@pytest.mark.parametrize("name", SCRIPTS)
def test_script_parses_and_can_be_run(name):
    script = DEPLOY / name
    assert os.access(script, os.X_OK), f"{name} is not executable"
    assert subprocess.run(["bash", "-n", str(script)], capture_output=True).returncode == 0


@pytest.mark.parametrize("name", SCRIPTS)
def test_script_explains_itself(name):
    helped = run(DEPLOY / name, "--help")
    assert helped.returncode == 0 and helped.stdout.startswith(f"usage: {name}")
    unknown = run(DEPLOY / name, "--no-such-option")
    assert unknown.returncode == 2 and "unknown option" in unknown.stderr


def test_installer_refuses_a_folder_that_is_no_bundle():
    refused = run(DEPLOY / "install-bundle.sh")          # the repository itself: no BUILD-INFO, no wheels/
    assert refused.returncode == 1 and "is not an offline bundle" in refused.stderr


def test_installer_refuses_another_python(tmp_path):
    app = bundle(tmp_path, python="9.9")
    refused = run(app / "mcp" / "deploy" / "install-bundle.sh", "--python", sys.executable)
    assert refused.returncode == 1 and "this bundle is for Python 9.9" in refused.stderr
    assert not (app.parent / "venv").exists()


def test_installer_refuses_another_cpu(tmp_path):
    app = bundle(tmp_path, arch="made-up-cpu")
    refused = run(app / "mcp" / "deploy" / "install-bundle.sh", "--python", sys.executable)
    assert refused.returncode == 1 and "this bundle is for made-up-cpu" in refused.stderr
    assert not (app.parent / "venv").exists()


def test_installer_refuses_a_bundle_with_an_altered_file(tmp_path):
    app = bundle(tmp_path)
    with (app / "mcp" / "deploy" / "cloudera-mcp.env.example").open("a") as example:
        example.write("# a line that was not there when the bundle was packed\n")
    refused = run(app / "mcp" / "deploy" / "install-bundle.sh", "--python", sys.executable)
    assert refused.returncode == 1 and "differs from what was packed" in refused.stderr
    assert not (app.parent / "venv").exists() and not (app.parent / "conf").exists()
