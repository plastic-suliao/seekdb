# Sourced from the project root by start.sh and check_env.sh.
library_python() {
    local candidate
    local -a candidates=("$PWD/.venv/bin/python" "$PWD/venv/bin/python")
    if [[ -n ${VIRTUAL_ENV:-} ]]; then
        candidates+=("$VIRTUAL_ENV/bin/python")
    fi
    candidates+=(python python3 "$HOME/seekdb-labs/lab0/.venv/bin/python" "$HOME/seekdb-labs/lab3/.venv/bin/python")
    if [[ -n ${LIBRARY_PYTHON:-} ]]; then
        candidates=("$LIBRARY_PYTHON")
    fi
    for candidate in "${candidates[@]}"; do
        if command -v "$candidate" >/dev/null && "$candidate" -c '
import sys
from importlib.metadata import version
if sys.version_info[:2] != (3, 12) or version("pyseekdb") != "1.4.0.post1":
    sys.exit(1)
for package in ("sentence-transformers", "torch", "PyMySQL", "pylibseekdb"):
    version(package)
' 2>/dev/null; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done
    echo '未找到符合要求的 Python 3.12 环境。请按 README.md 安装依赖并激活虚拟环境。' >&2
    return 1
}
