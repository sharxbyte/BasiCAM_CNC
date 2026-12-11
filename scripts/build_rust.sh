#!/usr/bin/env bash
# Builds the optional Rust accelerator (rust/basicam_rs).
#   ./scripts/build_rust.sh                build and install it into the project's .venv
#   ./scripts/build_rust.sh --wheel        only write dist/wheels/basicam_rs-<version>-*.whl
#   ./scripts/build_rust.sh --venv DIR     use another virtual environment
#   --release is accepted and is what this script always builds.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
venv="$root/.venv"
wheel_only=0
while [ $# -gt 0 ]; do
    case "$1" in
        --wheel) wheel_only=1 ;;
        --release) ;;
        --venv) [ $# -ge 2 ] || { echo "--venv needs a folder" >&2; exit 2; }; venv="$2"; shift ;;
        -h|--help) sed -n '2,6p' "$0"; exit 0 ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
    shift
done

if [ -x "$venv/bin/python" ]; then
    python="$venv/bin/python"
elif [ -n "${CI:-}" ]; then
    python="$(command -v python3)"   # GitHub Actions has no .venv
else
    echo "Virtual environment not found: $venv. Run: python3 -m venv .venv" >&2
    exit 1
fi
command -v cargo >/dev/null || export PATH="$HOME/.cargo/bin:$PATH"
command -v cargo >/dev/null || { echo "Rust is not installed. Get it from https://rustup.rs, then run this script again." >&2; exit 1; }

wheels="$root/dist/wheels"
"$python" -m pip install --quiet --disable-pip-version-check 'maturin>=1.7,<2.0'
mkdir -p "$wheels"
rm -f "$wheels"/basicam_rs-*linux*.whl
"$python" -m maturin build --release --locked --manifest-path "$root/rust/basicam_rs/Cargo.toml" --interpreter "$python" --out "$wheels"
built="$(ls "$wheels"/basicam_rs-*linux*.whl | head -n 1)"
echo "Wheel: $built"
if [ "$wheel_only" -eq 0 ]; then
    "$python" -m pip install --quiet --disable-pip-version-check --force-reinstall --no-deps "$built"
    (cd "$root" && "$python" -c 'import basicam.accel as a; print(a.status_line())')
fi
