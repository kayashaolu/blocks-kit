#!/bin/sh
# Assembles the admin app: the generic pages, one design file and that design's simulations.
#   sh kit/console/build-admin.sh <design.json> <simulations.js> <output folder>
# SERVICE_URL is the address of the Service that carries the observe API. PRODUCT_URL is the product's page.
set -eu
kit=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$3"
cp "$kit"/pages/*.html "$kit"/pages/*.js "$kit"/pages/*.css "$3/"
cp "$1" "$3/design.json"
cp "$2" "$3/simulations.js"
printf 'window.CONFIG={service:"%s",product:"%s"};\n' "$SERVICE_URL" "${PRODUCT_URL:-}" > "$3/config.js"
