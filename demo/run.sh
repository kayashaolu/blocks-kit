#!/bin/sh
# The demonstration, on this machine. Needs Docker and Python 3.11+.
#   sh demo/run.sh          takes the screenshots (needs a Chromium; set CHROMIUM to its path) and ends
#   sh demo/run.sh serve    leaves it running until Ctrl-C
set -eu
cd "$(dirname "$0")/.."
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/pip install -q -r demo/requirements.txt
. tests/containers.sh
PIDS=
trap 'for p in $PIDS; do kill "$p" 2>/dev/null || true; done; wait; remove_containers' EXIT
free_port() { .venv/bin/python -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'; }
rm -rf demo/build demo/data
SERVICE_URL= sh kit/console/build-admin.sh demo/design.json demo/simulations.js demo/build/admin
echo 'window.SIMULATIONS = {};' > demo/build/none.js
SERVICE_URL= sh kit/console/build-admin.sh tests/fixtures/tool-library-design.json demo/build/none.js demo/build/example

export FILES_DIR="$PWD/demo/data" FILES_BLOCK=photo-files FILES_SECRET="local-$$" DATABASE_URL="$RECORD_DATABASE_URL"
FILES_PORT=$(free_port); export FILES_ADDRESS="127.0.0.1:$FILES_PORT"
APP=127.0.0.1:$(free_port); EXAMPLE=127.0.0.1:$(free_port)
export FILES_UPLOAD_ORIGINS="http://$APP"
.venv/bin/gunicorn --threads 8 -b "$FILES_ADDRESS" --log-level warning kit.programs.file_server:app & PIDS="$PIDS $!"
# Made anew at each start: nothing here is worth keeping. In the cloud Render makes it (demo/render.yaml).
OWNER_KEY=$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(24))'); export OWNER_KEY
export PRINT_SHOP_ADDRESS="http://$APP" FILES_PUBLIC="http://$FILES_ADDRESS"
.venv/bin/gunicorn --threads 128 --graceful-timeout 3 -b "$APP" --log-level warning demo.photo_service.app:app & PIDS="$PIDS $!"
.venv/bin/python -m demo.summary_worker.worker & PIDS="$PIDS $!"
.venv/bin/gunicorn --threads 8 -b "$EXAMPLE" --log-level warning demo.example:app & PIDS="$PIDS $!"
for url in "$APP/health" "$EXAMPLE/health" "$FILES_ADDRESS/health"; do
  i=0; until curl -fs "http://$url" >/dev/null; do i=$((i + 1)); [ "$i" -lt 100 ] || exit 1; sleep 0.2; done
done
.venv/bin/python demo/produce.py "http://$APP"
.venv/bin/python -m kit.outside.tick daily-summary --design demo/design.json        # what the cron job runs
sleep 4        # programs write their events in batches
if [ "${1:-}" = serve ]; then
  echo "Console: http://$APP/admin/    The shelf: http://$APP/shelf/    (example design: http://$EXAMPLE/admin/)"
  echo "The owner's key, which the console asks for: $OWNER_KEY"; wait
else
  .venv/bin/python demo/screenshots.py "http://$APP" "http://$EXAMPLE"
fi
