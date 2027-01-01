# Sourced by tests/run.sh and demo/run.sh: a Postgres with pgvector and a Redis, on ports Docker picks, removed on exit.
PG=kit-test-pg-$$
REDIS=kit-test-redis-$$
remove_containers() { docker rm -f -v "$PG" "$REDIS" >/dev/null 2>&1 || true; }
trap remove_containers EXIT
trap 'exit 130' INT TERM
# With TLS, as in the cloud: two programs that share a connection fail at once there (tests/test_forked.py).
docker run -d --name "$PG" -e POSTGRES_PASSWORD=local -p 127.0.0.1::5432 pgvector/pgvector:pg17 -c max_connections=300 \
  -c ssl=on -c ssl_cert_file=/etc/ssl/certs/ssl-cert-snakeoil.pem -c ssl_key_file=/etc/ssl/private/ssl-cert-snakeoil.key >/dev/null
export KIT_TEST_TLS=1
docker run -d --name "$REDIS" -p 127.0.0.1::6379 redis:7-alpine >/dev/null
# -h: the server that only sets up the database does not listen on the network, so this waits for the real one.
i=0
until docker exec "$PG" pg_isready -q -h 127.0.0.1 -U postgres; do
  i=$((i + 1)); [ "$i" -lt 120 ] || { echo "Postgres did not start" >&2; exit 1; }; sleep 0.5
done
docker exec "$PG" psql -q -U postgres -c 'CREATE DATABASE record' -c 'CREATE DATABASE vectors' >/dev/null
PG_AT=$(docker port "$PG" 5432/tcp | head -1)
export RECORD_DATABASE_URL="postgresql://postgres:local@$PG_AT/record"
export VECTOR_DATABASE_URL="postgresql://postgres:local@$PG_AT/vectors"
export REDIS_URL="redis://$(docker port "$REDIS" 6379/tcp | head -1)/0"
