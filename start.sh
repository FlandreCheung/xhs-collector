#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"

for candidate in "${XHS_PYTHON:-python3.12}" python3.13 python3.14 python3.11 python3; do
  if command -v "$candidate" >/dev/null && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
    exec "$candidate" start.py "$@"
  fi
done

echo '需要 Python 3.11 或更高版本。' >&2
exit 1
