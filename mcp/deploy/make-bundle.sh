#!/usr/bin/env bash
# Makes an offline install bundle: this repository's files and, in `wheels/`, every Python package the MCP server
# needs, built for one kind of server. The bundle installs on a server that has no access to the internet.
#
#   mcp/deploy/make-bundle.sh                          # RHEL 8 family, x86_64, Python 3.11
#   mcp/deploy/make-bundle.sh --image almalinux:9 --python 3.12
#
# Needs Docker and access to the internet (the base image, the system packages, the Python package index).
# The wheels are collected inside a container of the kind of Linux the bundle is for, so a package that has to be
# compiled (kerberos) is compiled there, and the server it is installed on needs no compiler.
set -euo pipefail

image="almalinux:8"
python="3.11"
platform="linux/amd64"
out=""

usage() {
    cat <<'END'
usage: make-bundle.sh [--image IMAGE] [--python X.Y] [--platform linux/amd64|linux/arm64] [--out DIR]

  --image IMAGE     the Linux the bundle is for, as a container image with dnf (default: almalinux:8)
  --python X.Y      the Python the server will run (default: 3.11)
  --platform P      the CPU the bundle is for (default: linux/amd64)
  --out DIR         where the bundle is written (default: dist/ at the top of the repository)
END
}

while [ $# -gt 0 ]; do
    case "$1" in
        --image) image="$2"; shift 2 ;;
        --python) python="$2"; shift 2 ;;
        --platform) platform="$2"; shift 2 ;;
        --out) out="$2"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "make-bundle.sh: unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
done

here="$(cd "$(dirname "$0")" && pwd)"
top="$(cd "$here/../.." && pwd)"
[ -n "$out" ] || out="$top/dist"
mkdir -p "$out"
out="$(cd "$out" && pwd)"

command -v docker >/dev/null 2>&1 || { echo "make-bundle.sh: docker is not installed" >&2; exit 2; }
docker info >/dev/null 2>&1 || { echo "make-bundle.sh: the Docker daemon is not running" >&2; exit 2; }

version="$(sed -n 's/^version = "\(.*\)"$/\1/p' "$top/mcp/pyproject.toml")"
[ -n "$version" ] || { echo "make-bundle.sh: no version in mcp/pyproject.toml" >&2; exit 2; }

stage="$(mktemp -d "${TMPDIR:-/tmp}/cloudera-mcp-bundle.XXXXXX")"
trap 'rm -rf "$stage"' EXIT
mkdir "$stage/app"

# The repository's files as they are recorded: what is not committed does not go into the bundle.
if git -C "$top" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    source_is="commit $(git -C "$top" rev-parse HEAD)"
    if [ -n "$(git -C "$top" status --porcelain)" ]; then
        echo "make-bundle.sh: there are changes that are not committed: they are NOT in the bundle" >&2
    fi
    git -C "$top" archive --format=tar HEAD | tar -x -C "$stage/app"
else
    source_is="a copy of the files (not a git repository)"
    tar -C "$top" --exclude ./.venv --exclude ./dist --exclude ./build --exclude ./wheels --exclude '__pycache__' \
        --exclude '*.egg-info' --exclude ./.git -cf - . | tar -x -C "$stage/app"
fi

cat > "$stage/collect.sh" <<'END'
set -euo pipefail
python="$1"; version="$2"; source_is="$3"; image="$4"
command -v dnf >/dev/null 2>&1 || { echo "this image has no dnf: only the RHEL family is supported so far" >&2; exit 2; }
dnf -y -q install "python$python" "python$python-pip" "python$python-devel" gcc krb5-devel >/dev/null
. /etc/os-release
label="${PLATFORM_ID#platform:}"; [ -n "$label" ] || label="$ID$VERSION_ID"
arch="$(uname -m)"
tag="py$(echo "$python" | tr -d .)"
name="cloudera-mcp-$version-$label-$arch-$tag"

"python$python" -m venv /tmp/build
/tmp/build/bin/pip install -q --upgrade pip
cp -r /stage/app /tmp/app            # pip writes beside the source it builds
mkdir /tmp/wheels
/tmp/build/bin/pip wheel -q -c /tmp/app/constraints.txt "/tmp/app/mcp[kerberos]" -w /tmp/wheels
/tmp/build/bin/pip download -q --only-binary=:all: pip -d /tmp/wheels      # a pip that knows today's wheels

# What is inside, for those who review packages before they go onto a server.
/tmp/build/bin/python - /tmp/wheels <<'PY' > /tmp/PACKAGES.txt
import sys, zipfile
from email.parser import Parser
from pathlib import Path
rows = []
for wheel in sorted(Path(sys.argv[1]).glob("*.whl"), key=lambda p: p.name.lower()):
    with zipfile.ZipFile(wheel) as z:
        said = Parser().parsestr(z.read(next(n for n in z.namelist() if n.endswith(".dist-info/METADATA"))).decode())
    license = said.get("License-Expression") or ""
    if not license:
        license = "; ".join(c.split("::")[-1].strip() for c in said.get_all("Classifier", []) if c.startswith("License ::"))
    if not license:
        license = (said.get("License") or "").strip().splitlines()[0] if said.get("License") else "see the package"
    rows.append((said["Name"], said["Version"], license[:80], wheel.name))
width = [max(len(r[i]) for r in rows) for i in range(3)]
for r in rows:
    print(f"{r[0]:<{width[0]}}  {r[1]:<{width[1]}}  {r[2]:<{width[2]}}  {r[3]}")
PY

mkdir "/tmp/$name"
cp -r /stage/app/. "/tmp/$name/"
mv /tmp/wheels "/tmp/$name/wheels"
mv /tmp/PACKAGES.txt "/tmp/$name/wheels/PACKAGES.txt"
cat > "/tmp/$name/BUILD-INFO" <<INFO
name=$name
version=$version
python=$python
arch=$arch
label=$label
built_on=$PRETTY_NAME ($image)
built_with=$("python$python" --version 2>&1), $(/tmp/build/bin/pip --version | cut -d' ' -f1-2)
built_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
source=$source_is
INFO
chmod +x "/tmp/$name/mcp/deploy/install-bundle.sh"
(cd "/tmp/$name" && find . -type f ! -name SHA256SUMS -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > SHA256SUMS)
tar -C /tmp -czf "/out/$name.tar.gz" "$name"
(cd /out && sha256sum "$name.tar.gz" > "$name.tar.gz.sha256")
echo "$name" > /out/.last-bundle
END

echo "make-bundle.sh: collecting the wheels in $image ($platform), Python $python ..."
docker run --rm --platform "$platform" -v "$stage:/stage:ro" -v "$out:/out" "$image" \
    bash /stage/collect.sh "$python" "$version" "$source_is" "$image"

name="$(cat "$out/.last-bundle")"; rm -f "$out/.last-bundle"
echo "make-bundle.sh: wrote $out/$name.tar.gz"
echo "make-bundle.sh: $(tar -tzf "$out/$name.tar.gz" | grep -c '/wheels/.*\.whl$') wheels inside; the list is in wheels/PACKAGES.txt"
