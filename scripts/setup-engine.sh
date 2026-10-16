#!/bin/sh
# Reproduce the tested CPU runtime without replacing the inspection environment.
set -eu
MELOS_PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$MELOS_PROJECT_DIR"
MELOS_UV_CACHE=${MELOS_UV_CACHE:-/tmp/melos-uv-cache}
if [ ! -x .venv-ml/bin/python ]; then
    uv --cache-dir "$MELOS_UV_CACHE" venv --python 3.12 --no-python-downloads .venv-ml
fi
uv --cache-dir "$MELOS_UV_CACHE" pip install --python .venv-ml/bin/python \
    --index-url https://download.pytorch.org/whl/cpu \
    'torch==2.6.0+cpu' 'torchaudio==2.6.0+cpu' 'torchvision==0.21.0+cpu'
uv --cache-dir "$MELOS_UV_CACHE" pip install --python .venv-ml/bin/python \
    -r requirements-engine.lock -e '.[ml,dev]'
