#!/usr/bin/env bash
set -e
cd -- "$(dirname -- "$0")"
PY=""
for p in "$HOME/seekdb-labs/lab0/.venv/bin/python" "$HOME/seekdb-labs/lab3/.venv/bin/python"; do
 if [ -x "$p" ] && "$p" -c 'import pyseekdb,sentence_transformers' >/dev/null 2>&1; then PY="$p"; break; fi
done
if [ -z "$PY" ]; then echo '未找到原实验虚拟环境，请在已激活的 VS Code WSL 终端运行 python check_env.py'; exit 1; fi
"$PY" check_env.py
