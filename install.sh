#!/usr/bin/env sh
# Install a prebuilt finanzguru binary on Linux or macOS.
#
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/soheilrt/finanzguru-cli/main/install.sh | sh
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

usage() {
    cat <<'EOF'
Install finanzguru from GitHub releases.

Options:
  --version VERSION   Release tag/version (default: latest, e.g. v0.3.0 or 0.3.0)
  --dir DIR           Install directory (default: ~/.local/bin)
  --system            Install to /usr/local/bin (may require sudo)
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
            *) echo "error: unsupported Linux architecture: $arch" >&2; exit 1 ;;
        esac ;;
    *)
        echo "error: unsupported OS: $os (use install.ps1 on Windows)" >&2
        exit 1 ;;
esac

if [ "$VERSION" = "latest" ]; then
    url="https://github.com/$REPO/releases/latest/download/$asset"
else
    case "$VERSION" in
        v*) tag="$VERSION" ;;
        *) tag="v$VERSION" ;;
    esac
    url="https://github.com/$REPO/releases/download/$tag/$asset"
fi

tmp="$(mktemp "${TMPDIR:-/tmp}/finanzguru.XXXXXX")"
trap 'rm -f "$tmp"' EXIT

echo "Downloading $asset ($VERSION)..."
if command -v curl >/dev/null 2>&1; then
    curl -fL --retry 3 --connect-timeout 20 -o "$tmp" "$url"
elif command -v wget >/dev/null 2>&1; then
    wget -O "$tmp" "$url"
else
    echo "error: curl or wget is required" >&2
    exit 1
fi

if [ ! -s "$tmp" ]; then
    echo "error: downloaded file is empty: $url" >&2
    exit 1
fi
chmod 755 "$tmp"

if ! mkdir -p "$INSTALL_DIR" 2>/dev/null; then
    echo "error: cannot create $INSTALL_DIR (try --dir \"\$HOME/.local/bin\" or run with sudo)" >&2
    exit 1
fi
if [ ! -w "$INSTALL_DIR" ]; then
    echo "error: $INSTALL_DIR is not writable (use --dir \"\$HOME/.local/bin\" or run with sudo)" >&2
    exit 1
fi

target="$INSTALL_DIR/finanzguru"
mv -f "$tmp" "$target"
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
