#!/usr/bin/env bash
# Generates secrets/devhub.env once (idempotent). Never commit it.
set -euo pipefail
cd "$(dirname "$0")/.."
F=secrets/devhub.env
gen() { openssl rand -base64 32 | tr -dc 'A-Za-z0-9' | head -c 28; }
umask 077
# Roadmap secrets: topped up into an existing file (idempotent; values never printed)
topup() {
  for k in BACKUP_PASSPHRASE ALERT_WEBHOOK_TOKEN REGISTRY_NOTIFY_TOKEN REGISTRY_PASSWORD MINIO_ROOT_PASSWORD BACKUP_S3_SECRET_KEY; do
    grep -qE "^$k=" "$F" || echo "$k=$(gen)" >> "$F"
  done
  grep -qE '^REGISTRY_USER=' "$F" || echo "REGISTRY_USER=devhub-ci" >> "$F"
  grep -qE '^BACKUP_S3_ACCESS_KEY=' "$F" || echo "BACKUP_S3_ACCESS_KEY=devhub-backup" >> "$F"
  chmod 600 "$F"
}
[ -f "$F" ] && { topup; echo "$F exists, keeping it (roadmap keys topped up)"; exit 0; }
cat > "$F" <<EOT
# CSIR Dev Hub secrets - generated $(date -Iseconds)
POSTGRES_PASSWORD=$(gen)
KEYCLOAK_DB_PASSWORD=$(gen)
KEYCLOAK_ADMIN_PASSWORD=$(gen)
LDAP_ADMIN_PASSWORD=$(gen)
LDAP_DEMO_PASSWORD=$(gen)
OIDC_CLIENT_SECRET=$(gen)
GRAFANA_ADMIN_PASSWORD=$(gen)
CODER_ADMIN_EMAIL=admin@csir.local
CODER_ADMIN_PASSWORD=$(gen)Aa1!
PORTAL_OIDC_SECRET=$(gen)
PORTAL_SESSION_KEY=$(gen)$(gen)
PORTAL_FERNET_KEY=$(openssl rand -base64 32 | tr '+/' '-_')
GUAC_JSON_SECRET=$(openssl rand -hex 16)
GUAC_DB_PASSWORD=$(gen)
GUACADMIN_PASSWORD=$(gen)
# filled in by scripts/bootstrap.sh
CODER_SESSION_TOKEN=
OIDC_ISSUER_URL=
EOT
chmod 600 "$F"
topup
echo "wrote $F"
