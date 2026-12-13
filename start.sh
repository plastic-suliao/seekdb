#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
source ./library_python.sh
PY=$(library_python)
exec "$PY" -u launch.py "$@"
