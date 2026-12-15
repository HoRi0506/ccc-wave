#!/bin/sh
# Install the published Apple Silicon preview without compiling or changing shell profiles.
set -eu

fail() {
    printf 'CCC Wave: %s\n' "$1" >&2
    exit 1
}

install_wave() {
    umask 077
    original_path=$PATH
    export PATH=/usr/bin:/bin:/usr/sbin:/sbin
    version=0.0.2
    sha=8a9a78f79548689b57d19cb4af293ec2c0a0b4e3bf8e9851874422403353bee6
    base=https://github.com/HoRi0506/ccc-wave/releases/download/wave-cli-$version
    file=ccc-wave-$version.arm64_sequoia.bottle.tar.gz

    [ "$(uname -s)" = Darwin ] && [ "$(uname -m)" = arm64 ] ||
        fail 'Run in a native Apple Silicon terminal.'
    os=$(sw_vers -productVersion)
    [ "${os%%.*}" -ge 15 ] || fail 'Requires macOS 15 or newer.'
    [ "$(id -u)" != 0 ] || fail 'Run as your regular user without sudo.'
    /usr/bin/python3 -EsB -c 'import sys; sys.exit(sys.version_info < (3, 9))' ||
        fail 'System Python 3.9+ is required. Check Software Update.'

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
    curl -q -fsSL --proto '=https' --proto-redir '=https' "$base/$file" -o "$work/archive"
    actual=$(shasum -a 256 < "$work/archive")
    [ "${actual%% *}" = "$sha" ] || fail 'Release checksum mismatch.'
    tar -xOzf "$work/archive" "ccc-wave/$version/bin/ccc-wave" > "$work/ccc-wave"
    chmod 700 "$work/ccc-wave"
    [ "$("$work/ccc-wave" --version)" = "ccc-wave $version" ] || fail 'Version mismatch.'
    "$work/ccc-wave" setup
    mv -f "$work/ccc-wave" "$dest"
    "$dest" --version
    if [ "$(PATH=$original_path command -v ccc-wave || true)" != "$dest" ]; then
        echo 'To select this CLI, add the following line to your shell profile:'
        echo 'export PATH="$HOME/.local/ccc-wave/bin:$PATH"'
    fi
    echo 'Restart Codex and select CCC Wave.'
}

install_wave
