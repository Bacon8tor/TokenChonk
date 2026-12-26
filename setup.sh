#!/bin/sh
# Installs the clawd host tool into ~/.clawd-cyd (does not touch Claude settings).
set -e
here=$(cd "$(dirname "$0")" && pwd)
venv="$HOME/.clawd-cyd/venv"
if [ ! -x "$venv/bin/pip" ]; then
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || { echo "Python 3.10 or newer is needed"; exit 1; }
  python3 -m venv "$venv" || { rm -rf "$venv"; echo "Install the venv module first, e.g.: sudo apt install python3-venv"; exit 1; }
fi
[ -x "$venv/bin/clawd" ] && "$venv/bin/clawd" stop >/dev/null || true
"$venv/bin/pip" install --quiet --disable-pip-version-check "$here/host"
"$venv/bin/pip" install --quiet --disable-pip-version-check --force-reinstall --no-deps "$here/host"
mkdir -p "$HOME/.local/bin"
ln -sf "$venv/bin/clawd" "$HOME/.local/bin/clawd"
for d in /dev/ttyUSB* /dev/ttyACM*; do
  if [ -e "$d" ] && [ ! -w "$d" ]; then
    echo "No access to $d. Run this, then log out and in: sudo usermod -aG $(stat -c %G "$d") $USER"
  fi
done
echo "Done. Next: ~/.local/bin/clawd install"
