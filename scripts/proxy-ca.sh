#!/usr/bin/env bash
# Export the reverse proxy's internal CA root (Caddy local CA) to certs/devhub-local-root.crt so browsers / OSes /
# workspace images can trust https://*.devhub.local. Public certificate only (the CA key stays in the caddy-data volume).
set -euo pipefail
cd "$(dirname "$0")/.."
[ -n "${DOCKER_HOST:-}" ] || { [ -S /var/run/docker.sock ] && export DOCKER_HOST=unix:///var/run/docker.sock || export DOCKER_HOST=tcp://127.0.0.1:2375; }
mkdir -p certs
docker cp -q csir-devhub-proxy-1:/data/caddy/pki/authorities/local/root.crt certs/devhub-local-root.crt
openssl x509 -in certs/devhub-local-root.crt -noout -subject -enddate -fingerprint -sha256
echo "trust it: Linux: sudo cp certs/devhub-local-root.crt /usr/local/share/ca-certificates/ && sudo update-ca-certificates"
echo "          Windows: certutil -addstore -f Root certs\\devhub-local-root.crt (or import in the browser)"
