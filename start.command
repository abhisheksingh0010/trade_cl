#!/bin/bash
# Double-click to start the app on a Mac. The first start takes a minute or two.
cd "$(dirname "$0")" || exit 1
for python in python3.13 python3.12 python3.11 python3.10 python3; do
  command -v "$python" >/dev/null 2>&1 && "$python" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null && break
  python=""
done
if [ -z "$python" ]; then
  echo "Python is missing. Get it from https://www.python.org/downloads/ and start again."
  read -r -p "Press Enter to close." && exit 1
fi
if [ ! -x .venv/bin/python ]; then "$python" -m venv .venv || exit 1; fi
if ! cmp -s requirements.txt .venv/installed.txt; then
  echo "Installing. This happens only once after each update."
  .venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt && cp requirements.txt .venv/installed.txt || exit 1
fi
# The Mac must stay awake while the app runs, or the alerts would stop.
if command -v caffeinate >/dev/null 2>&1; then exec caffeinate -i .venv/bin/python -m trade; fi
exec .venv/bin/python -m trade
