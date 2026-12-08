#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
PY=""
for candidate in "$HOME/seekdb-labs/lab0/.venv/bin/python" "$HOME/seekdb-labs/lab3/.venv/bin/python"; do
 if [[ -x "$candidate" ]] && "$candidate" -c "from importlib.metadata import version; [version(x) for x in ('pyseekdb','sentence-transformers','torch','PyMySQL')]" >/dev/null 2>&1; then PY="$candidate"; break; fi
done
if [[ -z "$PY" ]]; then echo '未找到原实验虚拟环境（需含 pyseekdb、sentence-transformers、torch、PyMySQL）。不会自动安装或更换依赖。'; exit 1; fi
"$PY" - <<'PY'
import sys
from importlib.metadata import version
if sys.version_info[:2] != (3,12): raise SystemExit('课程环境要求 Python 3.12，当前：'+sys.version.split()[0])
actual=version('pyseekdb')
if actual != '1.4.0.post1': raise SystemExit('课程环境要求 pyseekdb 1.4.0.post1，当前：'+actual)
print('课程环境检查通过：Python',sys.version.split()[0],'/ pyseekdb',actual,'/ CPU线程=1',flush=True)
PY
export PYTHONUNBUFFERED=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 NUMEXPR_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false
exec "$PY" -u server.py
