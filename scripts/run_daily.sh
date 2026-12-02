#!/usr/bin/env bash
# Codzienny przebieg radaru na macOS/Linux. Logi: data/logs/radar-YYYY-MM-DD.log
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "Brak $PY — utwórz venv: python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
  exit 1
fi
mkdir -p "$ROOT/data/logs"
LOG="$ROOT/data/logs/radar-$(date +%Y-%m-%d).log"
cd "$ROOT"
export PYTHONIOENCODING=utf-8
"$PY" main.py scan >>"$LOG" 2>&1
