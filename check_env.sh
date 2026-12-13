#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
source ./library_python.sh
PY=$(library_python)
exec "$PY" check_env.py
