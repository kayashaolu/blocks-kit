#!/bin/sh
# Which gunicorns does the kit's /health thread step into, and do the others still start? Needs PyPI, so it is not part of
# tests/run.sh. Usage: sh tests/gunicorn_versions.sh 23.0.0 27.0.1 ...
set -eu
cd "$(dirname "$0")/.."
. tests/containers.sh
work=$(mktemp -d)
for v in "$@"; do
  python3 -m venv "$work/$v"
  # setuptools below 80: gunicorn 20 imports pkg_resources.
  "$work/$v/bin/pip" install -q "gunicorn==$v" 'setuptools<80' flask 'psycopg[binary]' redis
  echo "== gunicorn $v"
  PYTHONPATH="$PWD" "$work/$v/bin/python" tests/gunicorn_probe.py "$work/$v"
done
rm -rf "$work"
