#!/bin/sh
# All the tests. Needs Docker, Python 3.11+ and node 22.12+ (for the console). Usage: sh tests/run.sh [unittest arguments]
# The test that opens the console in a browser needs a Chromium (CHROMIUM is its path) and says so when it is skipped.
set -eu
cd "$(dirname "$0")/.."
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/pip install -q -r tests/requirements.txt
. tests/containers.sh
PATH="$PWD/.venv/bin:$PATH" .venv/bin/python -W ignore::ResourceWarning -m unittest ${@:-discover -s tests -t . -v}
