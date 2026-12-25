#!/usr/bin/env bash
# Installs the MCP server from an offline install bundle (made by make-bundle.sh). Uses no network.
#
#   cd /opt/cloudera-mcp-chat
#   tar -xzf cloudera-mcp-<version>-<system>-<cpu>-py<XY>.tar.gz && mv cloudera-mcp-<version>-* app
#   app/mcp/deploy/install-bundle.sh
#
# The bundle is `app`; the folder that holds it gets `venv`, `conf`, `secrets`, `log` and `run` beside it.
# Run it again after replacing `app` with a newer bundle: `conf` and `secrets` are left as they are.
set -euo pipefail

python=""
kerberos="yes"

usage() {
    cat <<'END'
usage: install-bundle.sh [--python PYTHON] [--no-kerberos]

  --python PYTHON   the Python to make the environment with (default: the pythonX.Y the bundle was made for)
  --no-kerberos     leave out the kerberos package (for a cluster reached with BACKEND_AUTH=basic)
END
}

while [ $# -gt 0 ]; do
    case "$1" in
        --python) python="$2"; shift 2 ;;
        --no-kerberos) kerberos="no"; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "install-bundle.sh: unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
done

stop() { echo "install-bundle.sh: $*" >&2; exit 1; }

app="$(cd "$(dirname "$0")/../.." && pwd)"
home="$(dirname "$app")"
[ -f "$app/BUILD-INFO" ] && [ -d "$app/wheels" ] || stop "$app is not an offline bundle (no BUILD-INFO, no wheels/).
  From a copy of the repository, install with: pip install -c constraints.txt './mcp[kerberos]'"

said() { sed -n "s/^$1=//p" "$app/BUILD-INFO"; }
version="$(said version)"; made_for_python="$(said python)"; made_for_arch="$(said arch)"
[ -n "$python" ] || python="python$made_for_python"

command -v "$python" >/dev/null 2>&1 || stop "$python is not installed. This bundle is for Python $made_for_python."
has="$("$python" -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
[ "$has" = "$made_for_python" ] || stop "$python is Python $has, and this bundle is for Python $made_for_python."
[ "$(uname -m)" = "$made_for_arch" ] || stop "this machine is $(uname -m), and this bundle is for $made_for_arch."

echo "install-bundle.sh: $(said name), into $home"
if command -v sha256sum >/dev/null 2>&1; then sum256="sha256sum"; else sum256="shasum -a 256"; fi
(cd "$app" && $sum256 --quiet -c SHA256SUMS) || stop "a file in the bundle differs from what was packed (SHA256SUMS)."

cd "$home"
[ -x venv/bin/python ] || "$python" -m venv venv
venv/bin/pip install -q --no-index --find-links "$app/wheels" --upgrade pip
if [ "$kerberos" = "yes" ]; then what="cloudera-mcp[kerberos]==$version"; else what="cloudera-mcp==$version"; fi
venv/bin/pip install -q --no-index --find-links "$app/wheels" --upgrade "$what"

mkdir -p conf/mcp secrets log run
chmod 700 secrets
if [ ! -e conf/mcp/cloudera-mcp.env ]; then
    cp "$app/mcp/deploy/cloudera-mcp.env.example" conf/mcp/cloudera-mcp.env
    chmod 600 conf/mcp/cloudera-mcp.env
    settings="conf/mcp/cloudera-mcp.env was made from the example: fill it in."
else
    settings="conf/mcp/cloudera-mcp.env was already there, and was left as it is."
fi

echo "install-bundle.sh: installed cloudera-mcp $(venv/bin/python -c 'import cloudera_mcp; print(cloudera_mcp.__version__)')"
cat <<END

  $settings
  Then, in $home:
    venv/bin/cloudera-mcp --env-file conf/mcp/cloudera-mcp.env --check     # the settings and the connections
    venv/bin/cloudera-mcp --env-file conf/mcp/cloudera-mcp.env             # start the server
  Running it as a service: "Running as a service, and remote access" in app/docs/en/install.md
END
