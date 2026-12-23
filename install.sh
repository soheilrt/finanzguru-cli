#!/usr/bin/env sh
# Install finanzguru on Linux or macOS.
#
# By default this downloads the prebuilt release asset. If that asset is not
# available (or --from-source is passed), it transparently downloads the source
# archive and builds a fast onedir bundle locally with PyInstaller (symlinked at
# $INSTALL_DIR/finanzguru); pass --onefile to the helper if you need the legacy
# single-file executable.
#
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/soheilrt/finanzguru-cli/main/install.sh | sh
#   curl -fsSL .../install.sh | sh -s -- --from-source
#   curl -fsSL .../install.sh | sh -s -- --version v0.3.0 --dir "$HOME/.local/bin"
#   ./install.sh --help
#
# Environment overrides:
#   FINANZGURU_VERSION       release tag or version (default: latest)
#   FINANZGURU_INSTALL_DIR   install directory (default: ~/.local/bin)
#   FINANZGURU_REPO          GitHub repo (default: soheilrt/finanzguru-cli)
set -eu

REPO="${FINANZGURU_REPO:-soheilrt/finanzguru-cli}"
VERSION="${FINANZGURU_VERSION:-latest}"
INSTALL_DIR="${FINANZGURU_INSTALL_DIR:-$HOME/.local/bin}"
FROM_SOURCE=0
NO_FALLBACK=0

usage() {
    cat <<'EOF'
Install finanzguru from GitHub.

Options:
  --version VERSION   Release tag/version (default: latest, e.g. v0.3.0 or 0.3.0)
  --dir DIR           Install directory (default: ~/.local/bin)
  --system            Install to /usr/local/bin (may require sudo)
  --from-source       Download the source archive and build locally with PyInstaller
  --no-fallback       Do not fall back to a local build if the prebuilt asset fails
  -h, --help          Show this help

Environment:
  FINANZGURU_VERSION, FINANZGURU_INSTALL_DIR, FINANZGURU_REPO
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --version)
            [ $# -ge 2 ] || { echo "error: --version requires a value" >&2; exit 2; }
            VERSION="$2"; shift 2 ;;
        --version=*)
            VERSION="${1#*=}"; shift ;;
        --dir)
            [ $# -ge 2 ] || { echo "error: --dir requires a value" >&2; exit 2; }
            INSTALL_DIR="$2"; shift 2 ;;
        --dir=*)
            INSTALL_DIR="${1#*=}"; shift ;;
        --system)
            INSTALL_DIR="/usr/local/bin"; shift ;;
        --from-source|--source)
            FROM_SOURCE=1; shift ;;
        --no-fallback)
            NO_FALLBACK=1; shift ;;
        -h|--help)
            usage; exit 0 ;;
        *)
            echo "error: unknown option: $1" >&2
            usage >&2
            exit 2 ;;
    esac
done

os="$(uname -s)"
arch="$(uname -m)"
case "$os" in
    Darwin)
        # Universal2 binary: runs natively on both Apple Silicon and Intel.
        asset="finanzguru-macos-universal" ;;
    Linux)
        case "$arch" in
            x86_64|amd64) asset="finanzguru-linux-x86_64" ;;
            aarch64|arm64) asset="finanzguru-linux-arm64" ;;
            *) asset="" ;;
        esac ;;
    *)
        echo "error: unsupported OS: $os (use install.ps1 on Windows)" >&2
        exit 1 ;;
esac

if [ "$VERSION" = "latest" ]; then
    prebuilt_url="https://github.com/$REPO/releases/latest/download/$asset"
    source_url="https://github.com/$REPO/archive/refs/heads/main.tar.gz"
else
    case "$VERSION" in
        v*) tag="$VERSION" ;;
        *) tag="v$VERSION" ;;
    esac
    prebuilt_url="https://github.com/$REPO/releases/download/$tag/$asset"
    source_url="https://github.com/$REPO/archive/refs/tags/$tag.tar.gz"
fi

if ! mkdir -p "$INSTALL_DIR" 2>/dev/null; then
    echo "error: cannot create $INSTALL_DIR (try --dir \"\$HOME/.local/bin\" or run with sudo)" >&2
    exit 1
fi
if [ ! -w "$INSTALL_DIR" ]; then
    echo "error: $INSTALL_DIR is not writable (use --dir \"\$HOME/.local/bin\" or run with sudo)" >&2
    exit 1
fi

work="$(mktemp -d "${TMPDIR:-/tmp}/finanzguru.XXXXXX")"
cleanup() { rm -rf "$work"; }
trap cleanup EXIT HUP INT TERM

fetch() {
    url="$1"
    out="$2"
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL --retry 3 --connect-timeout 20 -o "$out" "$url"
    elif command -v wget >/dev/null 2>&1; then
        wget -q -O "$out" "$url"
    else
        echo "error: curl or wget is required" >&2
        return 1
    fi
}

install_prebuilt() {
    [ -n "$asset" ] || return 1
    echo "Downloading prebuilt $asset ($VERSION)..."
    if ! fetch "$prebuilt_url" "$work/finanzguru"; then
        echo "Prebuilt binary is not available for this platform/version."
        return 1
    fi
    if [ ! -s "$work/finanzguru" ]; then
        echo "Downloaded prebuilt binary is empty."
        return 1
    fi
    chmod 755 "$work/finanzguru"
    mv -f "$work/finanzguru" "$INSTALL_DIR/finanzguru"
    return 0
}

install_from_source() {
    echo "Building finanzguru locally from source ($VERSION)..."
    python_bin=""
    for candidate in python3 python; do
        if command -v "$candidate" >/dev/null 2>&1 && \
           "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
            python_bin="$candidate"
            break
        fi
    done
    if [ -z "$python_bin" ]; then
        echo "error: building from source requires Python >= 3.10 (python3 not found)" >&2
        exit 1
    fi
    if ! command -v tar >/dev/null 2>&1; then
        echo "error: tar is required to unpack the source archive" >&2
        exit 1
    fi
    echo "Downloading source archive..."
    fetch "$source_url" "$work/source.tar.gz"
    mkdir -p "$work/src"
    tar -xzf "$work/source.tar.gz" -C "$work/src"
    src_dir="$(find "$work/src" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
    if [ -z "$src_dir" ] || [ ! -f "$src_dir/scripts/install_source.py" ]; then
        echo "error: downloaded source archive does not contain the expected files" >&2
        exit 1
    fi
    set -- --install-dir "$INSTALL_DIR"
    if [ "$os" = "Darwin" ]; then
        case "$arch" in
            arm64|x86_64) set -- "$@" --target-arch "$arch" ;;
        esac
    fi
    (cd "$src_dir" && "$python_bin" scripts/install_source.py "$@")
}

installed=0
if [ "$FROM_SOURCE" -eq 1 ]; then
    install_from_source
    installed=1
elif install_prebuilt; then
    installed=1
elif [ "$NO_FALLBACK" -eq 1 ] || [ -z "$asset" ]; then
    echo "error: no prebuilt binary available and fallback is disabled/unsupported" >&2
    exit 1
else
    echo "Falling back to a local build from source..."
    install_from_source
    installed=1
fi

if [ "$installed" -ne 1 ]; then
    echo "error: installation failed" >&2
    exit 1
fi

target="$INSTALL_DIR/finanzguru"
echo "Installed $target"
"$target" --version || true

case ":${PATH}:" in
    *":$INSTALL_DIR:"*)
        ;;
    *)
        echo
        echo "Note: $INSTALL_DIR is not in your PATH."
        echo "Add it with:"
        echo "  export PATH=\"$INSTALL_DIR:\$PATH\""
        echo "and append that line to your shell profile (~/.zshrc or ~/.bashrc)."
        ;;
esac
