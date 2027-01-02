#!/bin/bash
# Odysseus — one-command setup for Linux and macOS (native install).
#
#   ./install.sh
#
# Creates a local Python environment, installs dependencies, initializes the
# database and admin account, and tells you how to start the app. Safe to
# re-run; every step is idempotent.
#
# Docker users do not need this script — see website/setup.md ("Docker").
# macOS Apple Silicon users who want GPU-accelerated Cookbook should use
# ./start-macos.sh instead.
#
# Options:
#   --dev       also install requirements-dev.txt (test tooling)
#   --optional  also install requirements-optional.txt (OCR, PyMuPDF, torch)
#   -h, --help  show this help
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_DIR"

install_dev=0
install_optional=0
for arg in "$@"; do
    case "$arg" in
        --dev) install_dev=1 ;;
        --optional) install_optional=1 ;;
        -h|--help) sed -n '2,17p' "$0"; exit 0 ;;
        *) echo "Unknown option: $arg (try --help)" >&2; exit 2 ;;
    esac
done

# Friendly message on any failure — re-running is safe.
trap 'echo; echo "✗ Setup failed above. It is safe to re-run ./install.sh."; exit 1' ERR

echo "▶ Odysseus native setup"

# --- 1. Find a new-enough Python -------------------------------------------
# Odysseus requires Python >= 3.11.5 (soupsieve floor). Debian 12 ships 3.11.2,
# so prefer a newer interpreter when one is available.
PYTHON_BIN=""
for candidate in python3.14 python3.13 python3.12 python3.11 python3; do
    if command -v "$candidate" >/dev/null 2>&1; then
        if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11, 5) else 1)' 2>/dev/null; then
            PYTHON_BIN="$candidate"
            break
        fi
    fi
done

if [ -z "$PYTHON_BIN" ]; then
    cat >&2 <<'EOF'
✗ Odysseus needs Python 3.11.5 or newer (yours is older).

  Ubuntu 22.04 / Debian 12 ship Python 3.10 / 3.11.2. Either:
    - Install a newer Python (e.g. `sudo apt install python3.12` on 24.04+,
      or use https://docs.astral.sh/uv/ : `uv venv venv --python 3.12`), then re-run ./install.sh
    - Or use Docker instead: see website/setup.md ("Docker") — no Python needed.
EOF
    exit 1
fi

PY_VERSION="$("$PYTHON_BIN" -c 'import sys; print(".".join(map(str, sys.version_info[:3])))')"
echo "✓ Python $PY_VERSION ($PYTHON_BIN)"

# tmux powers Cookbook's background model downloads/serves; not required to run the app.
if ! command -v tmux >/dev/null 2>&1; then
    echo "! tmux not found — needed only for Cookbook background model downloads."
    echo "  Install it later with: sudo apt install tmux   (or: brew install tmux)"
fi

# --- 2. Create the virtual environment --------------------------------------
if [ ! -f venv/bin/activate ]; then
    "$PYTHON_BIN" -m venv venv
    echo "✓ Created virtualenv in venv/"
else
    echo "✓ Reusing virtualenv in venv/"
fi
# shellcheck disable=SC1091
source venv/bin/activate

# --- 3. Hash-pinned pip + certifi refresh -----------------------------------
# October 2026 eMudhra CA incident: a fresh Debian 12 venv seeds pip 23.0.1
# with a compromised-roots certifi. Install the hash-pinned bootstrap
# (requirements-bootstrap.txt) before any other package work so later
# downloads verify against a clean trust store.
echo "▶ Refreshing pip and certifi (hash-pinned)…"
python -m pip install --disable-pip-version-check --quiet \
    --require-hashes --only-binary=:all: --no-deps \
    -r requirements-bootstrap.txt

# --- 4. Advisory TLS trust check -------------------------------------------
# The October 2026 eMudhra CA incident means some systems carry distrusted CA
# certificates. Warn (do not abort) and point at the full check/docs.
if ! python scripts/check_ca_trust.py --system --python >/dev/null 2>&1; then
    echo "! TLS trust check reported a problem. See docs/tls-trust.md and run:"
    echo "    python scripts/check_ca_trust.py --system --python --verbose"
    echo "  Continuing anyway — pip may fail with certificate errors until the"
    echo "  system and Python certificate stores are fixed."
fi

# --- 5. Install dependencies -------------------------------------------------
echo "▶ Installing dependencies (this can take a few minutes)…"
python -m pip install --disable-pip-version-check -r requirements.txt
[ "$install_optional" -eq 1 ] && python -m pip install --disable-pip-version-check -r requirements-optional.txt
[ "$install_dev" -eq 1 ] && python -m pip install --disable-pip-version-check -r requirements-dev.txt

# --- 6. .env defaults ---------------------------------------------------------
if [ ! -f .env ]; then
    cp .env.example .env
    echo "✓ Copied .env.example → .env (edit it to configure providers)"
fi

# --- 7. Database + admin account ----------------------------------------------
# Non-interactive: setup.py generates a one-time admin password into
# data/.initial_admin_password when no admin exists and no password is set.
echo "▶ Initializing the database and admin account…"
ODYSSEUS_SKIP_ADMIN_PROMPT=1 python setup.py

if [ -f data/.initial_admin_password ]; then
    echo "! Your one-time admin password is in data/.initial_admin_password —"
    echo "  read it with:  cat data/.initial_admin_password"
    echo "  (it is deleted from the file after you change the password in Settings)"
fi

cat <<'EOF'

✓ Odysseus is set up. Next steps:

    source venv/bin/activate
    python app.py

Then open http://127.0.0.1:7011 in your browser and sign in.

  - The port comes from APP_PORT (default 7011); set it in .env or export it.
  - The Docker path (no Python needed) is documented in website/setup.md.
  - Troubleshooting: website/setup.md → "Troubleshooting & Advanced Setup".
EOF
