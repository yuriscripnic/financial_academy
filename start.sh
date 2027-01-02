#!/usr/bin/env bash
# Start Financial Market Lab (Streamlit app) with one command.
#
# Usage:
#   ./start.sh                       # start the app
#   ./start.sh --server.port 8502    # extra arguments are passed to streamlit
#
# The script uses the local .venv when present, creates it if missing and
# installs the project editable only when dependencies are missing.
# Environment variables (e.g. OPENCODE_API_KEY) and the optional .env file are
# read by the application itself; nothing sensitive is printed here.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

VENV="$ROOT_DIR/.venv"
PY="$VENV/bin/python"

if [[ ! -x "$PY" ]]; then
    echo "Criando ambiente virtual em $VENV..."
    if command -v uv >/dev/null 2>&1; then
        uv venv --python 3.12 "$VENV" >/dev/null 2>&1 || uv venv "$VENV"
        VIRTUAL_ENV="$VENV" uv pip install -e ".[dev]"
    else
        python3 -m venv "$VENV"
        "$PY" -m pip install --upgrade pip
        "$PY" -m pip install -e ".[dev]"
    fi
fi

if ! "$PY" -c "import streamlit, marketlab" >/dev/null 2>&1; then
    echo "Instalando dependências do projeto..."
    if command -v uv >/dev/null 2>&1; then
        VIRTUAL_ENV="$VENV" uv pip install -e ".[dev]"
    else
        "$PY" -m pip install -e ".[dev]"
    fi
fi

if [[ ! -f "$ROOT_DIR/.env" && -f "$ROOT_DIR/.env.example" ]]; then
    echo "Dica: copie .env.example para .env se quiser configurar variáveis (opcional)."
fi

echo "Iniciando Financial Market Lab (padrão: http://localhost:8501)..."
exec "$PY" -m streamlit run "$ROOT_DIR/src/marketlab/app/streamlit_app.py" "$@"
