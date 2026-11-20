#!/bin/sh
set -eu
cd /workspace
inputs=/opt/dsgeorref-python-inputs
export PYTHONDONTWRITEBYTECODE=1 UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
printf '%s\n' \
  '358e964f0babbd33e0769fb56378bc90c710d9f5611c763919e479d22a70efac  uv.lock' \
  '2eb4f9312f44e4c26e944ef2362831bc1179eacaa91f389d4d1e527e8a9b369d  pyproject.toml' \
  "9be5c21b78dbc371e739bc7faf3b007b8e607335f780bdd2e0dd44a6e3580d76  $inputs/cpython.tar.gz" \
  "23bf5552d220e0842b65c862097b2ebaeba0064b74eda5e565e77fd25969d8c8  $inputs/uv.tar.gz" \
  | sha256sum --check --strict

# Never install over a previously materialized interpreter or virtual environment.
test ! -e /usr/local/bin/python3.12
test ! -e .venv
/opt/conda/bin/python -I -B /venue/verify-cache.py "$inputs"
tar --no-same-owner --keep-old-files --strip-components=1 -xzf "$inputs/cpython.tar.gz" -C /usr/local
tar --no-same-owner --keep-old-files -xzf "$inputs/uv.tar.gz" -C "$inputs"
python=/usr/local/bin/python3.12
uv="$inputs/uv-x86_64-unknown-linux-gnu/uv"
"$python" -I -B -c 'import sys; assert sys.version_info[:3] == (3, 12, 13); print(sys.version)'
version=$("$uv" --version)
case "$version" in 'uv 0.12.19 '*) printf '%s\n' "$version" ;; *) exit 1 ;; esac

"$uv" --config-file "$inputs/resolver-config.toml" --cache-dir "$inputs/cache" sync \
  --frozen --offline --no-default-groups --python "$python" --no-python-downloads --no-build
"$uv" --no-config pip check --offline --python .venv/bin/python
"$python" -I -B /venue/verify-cache.py "$inputs" --installed
printf '%s\n' '358e964f0babbd33e0769fb56378bc90c710d9f5611c763919e479d22a70efac  uv.lock' \
  | sha256sum --check --strict
