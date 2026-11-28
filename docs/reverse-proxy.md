# Reverse proxy with TLS (roadmap item 2)

A single Caddy 2 front door (`docker-compose.proxy.yml`, enabled with `PROXY_ENABLED=true`) terminates TLS for:

| Hostname | Upstream |
|---|---|
| `https://portal.<domain>` | portal:8088 |
| `https://coder.<domain>` | coder:3000 (WebSockets for terminals/IDE pass through) |
| `https://sso.<domain>` | keycloak:8080 |
| `https://grafana.<domain>` | grafana:3000 |
| `https://guac.<domain>` | guacamole:8080 (`/` redirects to `/guacamole/`) |
| `https://registry.<domain>`, `https://minio.<domain>` | optional overlays (registry, MinIO console) |

HTTP (port 80) redirects to HTTPS, HSTS and basic security headers are set, and access logs go to stdout as JSON
(collected by the log pipeline when `LOGGING_ENABLED=true`).

## Modes

| Setting | PoC default | Real domain |
|---|---|---|
| `DEVHUB_DOMAIN` | `devhub.local` | e.g. `devhub.csir.co.za` |
| `TLS_ISSUER` | `internal` (Caddy local CA) | an e-mail address -> ACME (Let's Encrypt), or set `ACME_CA` to an internal ACME CA (step-ca, AD CS ACME) |
| DNS | none needed for tests (`curl --resolve`); hosts file for browsers | `*.devhub.csir.co.za` A/CNAME records to the proxy |
| Trust | `scripts/proxy-ca.sh` exports `certs/devhub-local-root.crt` to import into browsers / images | public CA, nothing to do |

`PROXY_CANONICAL=true` (`docker-compose.proxy-canonical.yml`) additionally moves the canonical URLs onto the https
hostnames: Coder access URL, Keycloak `KC_HOSTNAME` (+ `KC_PROXY_HEADERS=xforwarded`), the OIDC issuer and the portal's links.
Re-run `./scripts/start.sh` afterwards so bootstrap-identity re-registers the OIDC redirect URIs. Workspace agents then
connect to `https://coder.<domain>`, so with the internal CA the workspace images must trust the root (bake
`certs/devhub-local-root.crt` into the images) and resolve the names. With a real domain + ACME this is automatic.

## Verify

```bash
./scripts/test-proxy.sh     # 8 checks: 5 hostnames over verified TLS, http->https, HSTS, certificate SAN
```

PoC box result (2026-11-28): 8/8 passed in front-door mode. Canonical mode is built but not switched on in the PoC, because the
browser on the PoC box and the existing SSO tests use `http://172.17.0.1:*`, and the internal-CA trust in the workspace images isn't baked in yet.
For production, switch it on with a real domain.

Ports: 80 and 443 on the host (`PROXY_HTTP_PORT`, `PROXY_HTTPS_PORT`). On the laptop (Docker Desktop), set them to
8880/8443 if IIS or another service already holds 80/443.
