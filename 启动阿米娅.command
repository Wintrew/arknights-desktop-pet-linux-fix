#!/bin/sh
set -eu
cd "$(dirname "$0")"
if ! .venv/bin/python -c 'import PySide6.QtWidgets' 2>/dev/null; then
    if command -v uv >/dev/null 2>&1; then
        [ -x .venv/bin/python ] || uv venv --python 3.12 .venv
        uv pip install --python .venv/bin/python -r requirements.txt
    else
        python3 -m venv .venv
        .venv/bin/python -m pip install -r requirements.txt
    fi
fi
exec .venv/bin/python pet.py
