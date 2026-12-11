#!/usr/bin/env bash
# Run the isolated synthetic demo inside WSL, never against a real wiki.
set -euo pipefail
umask 077

usage() {
    echo 'Usage: bash windows-wsl.sh setup <absolute-metadata-path>'
    echo '       bash windows-wsl.sh start <absolute-demo-root>'
    echo '       bash windows-wsl.sh stop <absolute-demo-root>'
    echo 'Set WIKIKG_HTTP_PORT before setup if port 8787 is occupied.'
}

if [[ $# -ne 2 || ! "$1" =~ ^(setup|start|stop)$ || "$2" != /* ]]; then
    usage >&2
    exit 2
fi
if ! grep -qi microsoft /proc/sys/kernel/osrelease 2>/dev/null; then
    echo 'Run this script inside WSL2 Ubuntu, not Windows or macOS.' >&2
    exit 2
fi
if [[ $(id -u) == 0 ]]; then
    echo 'Use a regular WSL user, not root.' >&2
    exit 2
fi
HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
REPO=$(cd -- "$HERE/../../../../.." && pwd -P)
RUNNER="$HERE/run.py"
cd "$REPO"
action=$1
required=(python3 docker)
if [[ $action != stop ]]; then
    required+=(findmnt)
fi
if [[ $action == setup ]]; then
    required+=(node npm)
fi
for command in "${required[@]}"; do
    if ! command -v "$command" >/dev/null 2>&1; then
        echo "Missing $command. See docs/knowledge-graph-windows-demo.md." >&2
        exit 2
    fi
done
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
    echo 'Python 3.10 or newer is required.' >&2
    exit 2
fi
if ! docker info >/dev/null 2>&1; then
    echo 'The Docker daemon is unavailable in WSL.' >&2
    exit 2
fi
if [[ $action != stop ]]; then
    if ! docker compose version >/dev/null 2>&1; then
        echo 'Docker Compose v2 is unavailable in WSL.' >&2
        exit 2
    fi
    for path in "$REPO" "$HOME"; do
        fs=$(findmnt -n -o FSTYPE -T "$path")
        case "$fs" in
            9p | drvfs | fuse.drvfs | fuseblk)
                echo "Use the WSL Linux filesystem, not a Windows-mounted drive: $path" >&2
                exit 2
                ;;
        esac
    done
fi

if [[ $action == setup ]]; then
    manifest=$2
    if [[ ! -f "$manifest" ]]; then
        echo 'Pinned metadata file not found. See the Windows demo guide.' >&2
        exit 2
    fi
    export WIKIKG_HTTP_PORT=${WIKIKG_HTTP_PORT:-8787}
    if ! python3 - "$WIKIKG_HTTP_PORT" <<'PY'
import socket, sys
try:
    value = sys.argv[1]
    assert value.isascii() and value.isdigit() and 1024 <= int(value) <= 65535
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', int(value)))
except (AssertionError, OSError, ValueError):
    sys.exit(1)
PY
    then
        echo 'Loopback port unavailable or invalid. Set WIKIKG_HTTP_PORT and retry.' >&2
        exit 2
    fi
    work=$(mktemp -d "$HOME/wikikg-demo.XXXXXXXX")
    root="$work/demo"
    echo "Private demo root: $root"
    echo 'Building the isolated synthetic wiki. The first run needs internet access.'
    set -- setup --private-root "$root" --corpus-manifest "$manifest" --synthetic-only
    if [[ -n ${WIKIKG_SUBNET:-} ]]; then
        set -- "$@" --subnet "$WIKIKG_SUBNET"
    fi
    python3 -B "$RUNNER" "$@"
else
    root=$2
fi

if [[ $action == stop ]]; then
    python3 -B "$RUNNER" stop --private-root "$root" --synthetic-only
    exit
fi
python3 -B "$RUNNER" start --private-root "$root" --synthetic-only
echo "Sign in as Synthetic reviewer. Password file: $root/wiki/reviewer-password"
echo 'Open the loopback URL printed below, then Special:WikiKGSyntheticQuestions.'
echo 'Press Ctrl-C to stop the relay, then use the stop command in the guide.'
if python3 -u -B "$RUNNER" serve --private-root "$root" --synthetic-only; then
    exit 0
else
    relay_status=$?
    echo "Relay failed (exit $relay_status). Attempting to stop the demo services." >&2
    if python3 -B "$RUNNER" stop --private-root "$root" --synthetic-only; then
        echo 'Demo services stopped; retained files and volumes were not deleted.' >&2
    else
        echo "Could not stop the demo services. Retry the guide's stop command for: $root" >&2
    fi
    exit "$relay_status"
fi
