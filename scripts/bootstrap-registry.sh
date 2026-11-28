#!/usr/bin/env bash
# Internal registry bootstrap: bcrypt htpasswd for REGISTRY_USER (secrets/registry.htpasswd, chmod 600) and a local
# `docker login` so the host can push. Idempotent; never prints the password.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -n "${DOCKER_HOST:-}" ] || { [ -S /var/run/docker.sock ] && export DOCKER_HOST=unix:///var/run/docker.sock || export DOCKER_HOST=tcp://127.0.0.1:2375; }
envget(){ grep -E "^$1=" "$2" 2>/dev/null | tail -1 | cut -d= -f2-; }
U=$(envget REGISTRY_USER secrets/devhub.env); P=$(envget REGISTRY_PASSWORD secrets/devhub.env); PORT=$(envget REGISTRY_PORT .env); PORT=${PORT:-5000}
[ -n "$U" ] && [ -n "$P" ] || { echo "REGISTRY_USER/REGISTRY_PASSWORD missing: run scripts/gen-secrets.sh"; exit 1; }
[ -d secrets/registry.htpasswd ] && rmdir secrets/registry.htpasswd   # docker created a dir when the file was missing
if [ ! -s secrets/registry.htpasswd ]; then
  umask 077
  docker run --rm -e U="$U" -e P="$P" csir-devhub/portal:local python -c \
    "import bcrypt,os; print(os.environ['U']+':'+bcrypt.hashpw(os.environ['P'].encode(), bcrypt.gensalt(10)).decode())" > secrets/registry.htpasswd
  chmod 600 secrets/registry.htpasswd   # registry reads it as root inside the container
  echo "registry: htpasswd written for $U"
fi
if curl -s -o /dev/null -m 3 "http://127.0.0.1:$PORT/v2/"; then
  printf '%s' "$P" | docker login -u "$U" --password-stdin "localhost:$PORT" >/dev/null 2>&1 && echo "registry: docker login localhost:$PORT ok"
else echo "registry: not running yet (./scripts/dc.sh up -d registry), skip docker login"; fi
