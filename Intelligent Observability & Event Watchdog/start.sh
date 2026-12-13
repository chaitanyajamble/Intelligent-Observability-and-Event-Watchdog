#!/usr/bin/env bash
cd "$(dirname "$0")" || exit 1
for candidate in python3.13 python3.12 python3.11 python3 python; do
  if "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))' >/dev/null 2>&1; then
    exec "$candidate" run.py
  fi
done
echo "Python 3.11 or newer was not found. Install it from https://www.python.org/downloads/"
exit 1
