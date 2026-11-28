#!/usr/bin/env bash
# Off-site copies of backup sets in S3-compatible storage (MinIO in the PoC stack, or MinIO/S3 at another site).
#   scripts/offsite.sh push <backup-dir>     upload a set and verify it (object count + bytes + manifest sha256)
#   scripts/offsite.sh list                  backup sets in the bucket
#   scripts/offsite.sh fetch <stamp|latest>  download a set into $BACKUP_DIR (then: scripts/restore.sh <stamp> --verify)
# Config: .env BACKUP_S3_ENDPOINT (e.g. http://minio:9000 or https://s3.af-south-1.amazonaws.com), BACKUP_S3_BUCKET,
# BACKUP_S3_PREFIX (default devhub); secrets/devhub.env BACKUP_S3_ACCESS_KEY / BACKUP_S3_SECRET_KEY.
# Uses the MinIO client in a throw-away container (credentials passed by env, never on the command line).
set -euo pipefail
PY=${PYTHON:-python3}   # Windows/Git Bash: devhub.ps1 sets PYTHON
cd "$(dirname "$0")/.."
[ -n "${DOCKER_HOST:-}" ] || { [ -S /var/run/docker.sock ] && export DOCKER_HOST=unix:///var/run/docker.sock || export DOCKER_HOST=tcp://127.0.0.1:2375; }
envget(){ grep -E "^$1=" "$2" 2>/dev/null | tail -1 | cut -d= -f2- || true; }
EP=${BACKUP_S3_ENDPOINT:-$(envget BACKUP_S3_ENDPOINT .env)}
BUCKET=${BACKUP_S3_BUCKET:-$(envget BACKUP_S3_BUCKET .env)}; BUCKET=${BUCKET:-csir-backups}
PREFIX=${BACKUP_S3_PREFIX:-$(envget BACKUP_S3_PREFIX .env)}; PREFIX=${PREFIX:-devhub}
AK=${BACKUP_S3_ACCESS_KEY:-$(envget BACKUP_S3_ACCESS_KEY secrets/devhub.env)}
SK=${BACKUP_S3_SECRET_KEY:-$(envget BACKUP_S3_SECRET_KEY secrets/devhub.env)}
BACKUP_DIR=${BACKUP_DIR:-$(envget BACKUP_DIR .env)}; BACKUP_DIR=${BACKUP_DIR:-/workspace/csir-backups}
MC_IMAGE=${MC_IMAGE:-cgr.dev/chainguard/minio-client:latest}
[ -n "$EP" ] || { echo "offsite: BACKUP_S3_ENDPOINT not set (off-site copies disabled)"; exit 3; }
[ -n "$AK" ] && [ -n "$SK" ] || { echo "offsite: BACKUP_S3_ACCESS_KEY/BACKUP_S3_SECRET_KEY missing in secrets/devhub.env"; exit 2; }
export MC_HOST_offsite="${EP%%://*}://${AK}:${SK}@${EP#*://}"
NET=(); docker network inspect csir-devhub-core >/dev/null 2>&1 && NET=(--network csir-devhub-core)
# Git Bash on Windows: pass Windows-style host paths to docker and stop MSYS rewriting container paths (/src, /dst)
hostpath(){ if command -v cygpath >/dev/null 2>&1; then cygpath -m "$1"; else echo "$1"; fi; }
mc(){ local vol="$1"; shift; MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*' docker run --rm --user 0 "${NET[@]}" -e MC_HOST_offsite -e HOME=/tmp $vol "$MC_IMAGE" "$@"; }
T="offsite/$BUCKET/$PREFIX"

case "${1:-}" in
push)
  SRC=$(cd "${2:?backup dir}" && pwd); STAMP=$(basename "$SRC")
  mc "-v $(hostpath "$SRC"):/src:ro" mirror --quiet --overwrite /src "$T/$STAMP" >/dev/null
  # verify: every local file present remotely with the same size; manifest round-trips byte-identical
  TMPD=$(mktemp -d); trap 'rm -rf "$TMPD"' EXIT   # temp files, not <(...): Windows Python cannot open /dev/fd/N
  mc "" ls --recursive --json "$T/$STAMP/" > "$TMPD/ls.json"; mc "" cat "$T/$STAMP/manifest.json" > "$TMPD/manifest.json"
  "$PY" - "$(hostpath "$SRC")" "$(hostpath "$TMPD/ls.json")" "$(hostpath "$TMPD/manifest.json")" <<'PY'
import json, os, sys, hashlib
src, remote, man = sys.argv[1], {}, open(sys.argv[3], "rb").read()
for line in open(sys.argv[2]):
    o = json.loads(line)
    if o.get("type") == "file": remote[o["key"]] = o["size"]
local = {os.path.relpath(os.path.join(r, f), src): os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(src) for f in fs}
missing = [k for k in local if remote.get(k) != local[k]]
same = hashlib.sha256(man).hexdigest() == hashlib.sha256(open(os.path.join(src, "manifest.json"), "rb").read()).hexdigest()
print(json.dumps({"objects": len(remote), "bytes": sum(remote.values()), "local_files": len(local), "mismatched": missing[:5], "manifest_ok": same}))
sys.exit(0 if not missing and same else 1)
PY
  ;;
list) mc "" ls "$T/" ;;
fetch)
  S=${2:?stamp|latest}
  [ "$S" = latest ] && S=$(mc "" ls "$T/" | awk '{print $NF}' | tr -d / | grep -E '^[0-9]{8}-[0-9]{6}$' | sort | tail -1)
  [ -n "$S" ] || { echo "offsite: no backup sets in $T"; exit 1; }
  umask 077; mkdir -p "$BACKUP_DIR/$S"
  mc "-v $(hostpath "$BACKUP_DIR/$S"):/dst" mirror --quiet --overwrite "$T/$S" /dst >/dev/null
  MSYS_NO_PATHCONV=1 docker run --rm -v "$(hostpath "$BACKUP_DIR/$S"):/dst" alpine:3.20 chown -R "$(id -u):$(id -g)" /dst
  echo "offsite: fetched $S -> $BACKUP_DIR/$S (next: scripts/restore.sh $S --verify)"
  ;;
*) sed -n '2,7p' "$0"; exit 2 ;;
esac
