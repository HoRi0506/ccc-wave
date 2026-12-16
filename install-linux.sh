#!/bin/sh
# Install the published Linux preview without compiling or changing shell profiles.
set -eu

fail() {
    printf 'CCC Wave: %s\n' "$1" >&2
    exit 1
}

install_wave() {
    umask 077
    original_path=$PATH
    export PATH=/usr/bin:/bin:/usr/sbin:/sbin
    version=0.0.13
    [ "$(uname -s)" = Linux ] || fail 'Use install.sh for macOS.'
    case "$(uname -m)" in
        aarch64|arm64)
            arch=arm64
            sha=8a4c0969e7a6a13f03e9e784a14a1d92d95f3fb965eef3f82f0fe24211efd59d ;;
        x86_64)
            arch=x86_64
            sha=cfc427994e058e53748e1714beee20b08b6d7f9e4ff2b6f98dd42522159e77f4 ;;
        *) fail 'Linux ARM64 or x86-64 required.' ;;
    esac
    base=https://github.com/HoRi0506/ccc-wave/releases/download/wave-cli-$version
    file=ccc-wave-$version-linux-$arch.tar.gz
    [ "$(id -u)" != 0 ] || fail 'Run as your regular user without sudo.'
    /usr/bin/python3 -EsB -c 'import sys; sys.exit(sys.version_info < (3, 10) or not hasattr(__import__("os"),"pidfd_open"))' ||
        fail 'Linux with system Python 3.10+ and pidfd support required.'

    /usr/bin/python3 -EsB - <<'PYTHON' || fail 'Requires glibc 2.35 or newer (Ubuntu 22.04+).'
import os
import sys
try:
    version = os.confstr("CS_GNU_LIBC_VERSION").split()[1]
    sys.exit(tuple(map(int, version.split(".")[:2])) < (2, 35))
except (AttributeError, IndexError, OSError, ValueError):
    sys.exit(1)
PYTHON

    dir=$HOME/.local/ccc-wave/bin
    /usr/bin/python3 -EsB - "$dir" <<'PY'
import os, stat, sys
from pathlib import Path
home = Path.home()
if not home.is_absolute() or home == Path('/') or home.resolve() != home:
    sys.exit('Use a real absolute home directory.')
path = home
for part in Path(sys.argv[1]).relative_to(home).parts:
    path /= part
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
        sys.exit('Unsafe install directory: ' + str(path))
PY
    dest=$dir/ccc-wave
    if [ -L "$dest" ] || { [ -e "$dest" ] && [ ! -f "$dest" ]; }; then
        fail 'Unexpected destination. Existing installation left in place.'
    fi
    work=$(mktemp -d "$dir/.install.XXXXXXXX")
    trap 'rm -rf "$work"' EXIT
    trap 'exit 1' HUP INT TERM
    if [ "$#" -eq 1 ]; then
        cp -- "$1" "$work/archive"
    elif [ "$#" -eq 0 ]; then
        curl -q -fsSL --proto '=https' --proto-redir '=https' "$base/$file" -o "$work/archive"
    else
        fail 'Usage: sh install-linux.sh [verified local release archive]'
    fi
    actual=$(sha256sum < "$work/archive")
    [ "${actual%% *}" = "$sha" ] || fail 'Release checksum mismatch.'
    tar -xOzf "$work/archive" "ccc-wave/$version/bin/ccc-wave" > "$work/ccc-wave"
    chmod 700 "$work/ccc-wave"
    [ "$("$work/ccc-wave" --version)" = "ccc-wave $version" ] || fail 'Version mismatch.'
    "$work/ccc-wave" setup
    mv -fT "$work/ccc-wave" "$dest"
    "$dest" --version
    if [ "$(PATH=$original_path command -v ccc-wave || true)" != "$dest" ]; then
        echo 'To select this CLI, add the following line to your shell profile:'
        echo 'export PATH="$HOME/.local/ccc-wave/bin:$PATH"'
    fi
    echo 'Restart Codex and select CCC Wave.'
}

install_wave "$@"
