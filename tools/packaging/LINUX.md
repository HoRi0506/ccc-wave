# Linux candidate builds

Use an isolated Ubuntu 22.04 build directory. The public Mac seed alone cannot
produce the Linux CLI. Use the matching engine checkout, Rust 1.94, GNU
linker and glibc 2.35 for the target. The cross build needs the Jammy
x86-64 sysroot and x86_64-linux-gnu-gcc. Keep the default macOS archive
untouched. Build once per target with `arch=arm64` or `arch=x86_64`.

```sh
set -eu
case "$arch" in
    arm64) triple=aarch64-unknown-linux-gnu ;;
    x86_64) triple=x86_64-unknown-linux-gnu ;;
    *) exit 1 ;;
esac
export RUSTFLAGS="--remap-path-prefix=$HOME=/home/build -C strip=symbols"
export CCC_INSTALL_HOME=/home/ccc
engine=$(cd ../ccc-orchestrator && pwd)
(cd "$engine" && cargo build --locked --release --features wave --target "$triple" \
    --bin ccc-orchestrator --example ccc_dashboard --example rust_structure_audit)
mkdir -p target
export CCC_LINUX_ARCHIVE="$PWD/target/$arch.tar.gz"
python3 -B tools/packaging/linux_bundle.py "$engine/target/$triple/release" "$arch" "$CCC_LINUX_ARCHIVE"
cargo build --locked --release --target "$triple"
python3 -B tools/packaging/linux_release.py "target/$triple/release/ccc-wave" "$arch" dist
```

Verify the SHA-256 in install-linux.sh against the generated artifact. On the
matching architecture, use `sh install-linux.sh PATH_TO_ARCHIVE` to test the
same checksum, extraction, setup and version checks without publishing.
Exercise setup twice, dashboard, provider checks, parallel proposals,
correction and recovery. An offline fixture run does not prove access to an
agent subscription. Do not copy credentials or histories into a test VM.
