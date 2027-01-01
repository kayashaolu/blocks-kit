#!/bin/sh
# The laptop leg: no Docker. Python 3.11+ and node 22.12+. About five minutes on a small machine.
#   1. the suite's own tests against the laptop's engines, with waitress: once with Valkey, once with fakeredis
#   2. the demonstration started by python -m kit.laptop, used, broken, stopped and started again
set -eu
cd "$(dirname "$0")/.."
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/pip install -q -r kit/laptop/requirements-laptop.txt
export PATH="$PWD/.venv/bin:$PATH"
for kv in valkey fakeredis; do
  echo "== the suite on the laptop engines, key value: $kv"
  KIT_TEST_SERVER=waitress python -m kit.laptop.engines --kv "$kv" run -- \
    python -W ignore::ResourceWarning -m unittest discover -s tests -t .
done
echo "== the demonstration on the laptop"
KIT_TEST_LAPTOP=1 python -W ignore::ResourceWarning -m unittest -v tests.test_laptop
