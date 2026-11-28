# Running CSIR Dev Hub locally on a Windows 11 laptop (Docker Desktop)

Single-user local run of the full control plane at `http://localhost:<port>`. Project folder used on the
Technical Lead's laptop: `D:\CSIR\Projects\devhub`.

## Prerequisites
- Docker Desktop (WSL2 backend) running. Its memory cap comes from `%USERPROFILE%\.wslconfig` (`[wsl2] memory=`);
  8 GB is enough for the stack + one `ubuntu-server` workspace (~3.5 GB used); give it 12 GB+ for desktop/Kali workspaces too.
- Git for Windows (provides `bash.exe`, `openssl`, `curl`) and Python 3.10+ from python.org (`python.exe`/`py.exe`).
- Free ports 3000, 3001, 8080, 8088, 8089, 9090 (else change them in `.env`).
- No KVM: Docker Desktop on Windows has no `/dev/kvm`, so the `ubuntu-vm` / `windows-kvm` templates and the libvirt
  service stay off (`KVM_ENABLED=false`).

## Get the code
```powershell
git clone -c core.autocrlf=false https://github.com/uNdabezinhle/csir-dev-hub.git D:\CSIR\Projects\devhub
cd D:\CSIR\Projects\devhub
```
`.gitattributes` keeps shell/python/terraform files LF on Windows.

## Start / stop
```powershell
cd D:\CSIR\Projects\devhub
powershell -ExecutionPolicy Bypass -File .\scripts\start-desktop.ps1   # first run: secrets, image builds, bootstrap (15-30 min)
powershell -ExecutionPolicy Bypass -File .\scripts\stop-desktop.ps1    # stop (volumes/data kept)
powershell -ExecutionPolicy Bypass -File .\scripts\devhub.ps1 scripts/dc.sh ps          # any bash script
powershell -ExecutionPolicy Bypass -File .\scripts\devhub.ps1 scripts/test-mfa.py       # any python script
```
`start-desktop.ps1` is idempotent: it copies `.env.desktop.example` to `.env` (first run), generates
`secrets\devhub.env` (Git Bash + openssl; ACL restricted to the current user with `icacls`), runs `scripts/start.sh`
(compose up, identity bootstrap, Coder first user + portal token, Guacamole bootstrap, workspace image builds for
`DESKTOP_TEMPLATES`, template push, `admin/demo-ubuntu` workspace).

## URLs
| Service | URL | Login |
|---|---|---|
| Portal / admin console | http://localhost:8088 | `admin` / `CODER_ADMIN_PASSWORD`, or "Sign in with CSIR SSO" |
| Coder (VS Code in the browser) | http://localhost:3000 | `admin@csir.local` / `CODER_ADMIN_PASSWORD`, or SSO |
| Keycloak admin | http://localhost:8080/admin/master/console/ | `admin` / `KEYCLOAK_ADMIN_PASSWORD` (realm `csir`) |
| Grafana | http://localhost:3001 | `admin` / `GRAFANA_ADMIN_PASSWORD` |
| Prometheus | http://localhost:9090 | - |
| Guacamole | http://localhost:8089/guacamole/ | via portal RDP button; `guacadmin` / `GUACADMIN_PASSWORD` |
| Requests and approvals | http://localhost:8088/requests | portal login |
| Alert inbox | http://localhost:8088/admin/alerts | portal admin |
| Alertmanager | http://localhost:9093 | - (`ALERTING_ENABLED`) |
| Audit and security logs | Grafana -> Dashboards -> "CSIR Dev Hub - Audit & Security" | Grafana login (`LOGGING_ENABLED`) |
| Cost and idle dashboards | Grafana -> Dashboards (cost / usage) | Grafana login |
| Registry | `localhost:5000` (`docker push localhost:5000/<repo>:<tag>`) | `REGISTRY_USER` / `REGISTRY_PASSWORD` (`REGISTRY_ENABLED`) |
| MinIO S3 API (off-site backup target) | http://127.0.0.1:9000 | `BACKUP_S3_ACCESS_KEY` / `BACKUP_S3_SECRET_KEY` (`MINIO_ENABLED`) |

SSO demo users (LDAP, forced TOTP enrolment on first login): see `identity/roles.json`; password `LDAP_DEMO_PASSWORD`.
All keys are in `secrets\devhub.env` (never committed).

## How the Docker Desktop overlay works (`docker-compose.desktop.yml`, `DESKTOP_MODE=true`)
- **One issuer for browser and containers.** `HOST_IP=localhost`, so the Keycloak issuer is
  `http://localhost:8080/realms/csir`. Inside `coder` and `portal`, a `socat` relay bound to the container's own
  `127.0.0.1:8080` forwards to `keycloak:8080` (the portal also relays 3000/3001/8089/9090). Browser and Coder see the
  same issuer string, so there is no issuer mismatch (the failure that crash-looped Coder in public mode).
- **Workspaces reach Coder via `host.docker.internal`.** Templates rewrite a `localhost`/`127.0.0.1` access URL to
  `host.docker.internal` for the agent (no-op on a server whose access URL is a LAN IP/DNS name).
- **Docker socket.** Docker Desktop exposes `/var/run/docker.sock` as `root:root 0660`, hence `DOCKER_GID=0`.
- **node-exporter** binds `/` read-only without `rslave` (not supported in the Docker Desktop VM); metrics are
  of the Docker Desktop VM, not of Windows.
- `scripts/devhub.ps1` sets `DOCKER_HOST` from the active Docker context, `PYTHON`, UTF-8 Python I/O and excludes container paths
  (`/var`, `/tmp`, ...) from MSYS path conversion before calling the bash/python scripts.

## Roadmap features on the laptop (release 1a55a13 and later)
`start-desktop.ps1` upgrades an existing install in place: it appends the new settings from `.env.desktop.example` to
`.env` (existing values are never changed), tops up `secrets\devhub.env` with the new keys (registry, MinIO, off-site
backup, alert webhook, backup passphrase - values are generated, never printed), creates `secrets\registry.htpasswd`,
builds the extra workspace images and pushes their templates. Volumes, users and running workspaces are kept.

| Feature | Laptop | Switch |
|---|---|---|
| Requests, approvals, auto-provision, TTL clean-up | on (built into the portal) | - |
| Idle auto-shutdown, cost and usage metrics/dashboards | on (built in) | - |
| Registry + Trivy scan-on-push | on | `REGISTRY_ENABLED` |
| Loki + Alloy audit logs, retention, dashboard | on | `LOGGING_ENABLED`, `LOG_RETENTION_HOURS` |
| Alertmanager + alert rules, portal alert inbox | on (no e-mail/Teams: no SMTP/webhook configured) | `ALERTING_ENABLED` |
| MinIO off-site backup (`scripts/backup.sh` uploads and verifies) | on | `MINIO_ENABLED`, `BACKUP_S3_ENDPOINT` |
| Templates `jupyter` (CPU), `dotnet-java`, `embedded-arm` | on (images built on first start) | `DESKTOP_EXTRA_TEMPLATES` |
| Caddy TLS proxy on 80/443 | **off** (needs Windows changes, see below) | `PROXY_ENABLED` |
| KVM / Windows / Windows 11 templates, Kali | **off** | - |
| Jupyter GPU option, AD/Entra sign-in, k3s scale-out | not applicable on a laptop (need a GPU / CSIR directory / cluster) | - |

### Memory (Docker Desktop VM is capped by `.wslconfig`)
Measure with `docker stats --no-stream`. The extra services cost roughly: Loki + Alloy 0.4-0.6 GB (the heavy ones), MinIO
~0.15 GB, registry and Alertmanager ~0.05 GB each. If the 8 GB cap is tight, set `LOGGING_ENABLED=false` (and/or
`MINIO_ENABLED=false`) in `.env` and run `devhub.ps1 scripts/dc.sh up -d --remove-orphans`. Do not change `.wslconfig`
without deciding to: raising it needs `wsl --shutdown` and a Docker Desktop restart.

### Backup with off-site copy
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\devhub.ps1 scripts/backup.sh          # local set + MinIO copy + verification
powershell -ExecutionPolicy Bypass -File .\scripts\devhub.ps1 scripts/offsite.sh list
powershell -ExecutionPolicy Bypass -File .\scripts\devhub.ps1 scripts/restore.sh latest --verify
```
Backups go to `..\csir-backups` (next to the repo). MinIO runs on the same laptop, so on a laptop it only proves the
path; point `BACKUP_S3_ENDPOINT` at storage in another place for a real off-site copy. Keep `BACKUP_PASSPHRASE` (in
`secrets\devhub.env`) somewhere safe: backups cannot be decrypted without it.

### Registry login
`start-desktop.ps1` runs `docker login localhost:5000` with `REGISTRY_USER` (Docker stores it in its normal credential
store). Then: `docker tag alpine:3.20 localhost:5000/demo/alpine:1; docker push localhost:5000/demo/alpine:1` and watch the
scan in the portal (Admin -> Images).

### Optional: Caddy TLS front door (`*.devhub.local`) - not enabled, needs your approval
These are Windows-level changes the scripts never make for you:
1. Add to `C:\Windows\System32\drivers\etc\hosts` (as administrator):
   `127.0.0.1 portal.devhub.local coder.devhub.local sso.devhub.local grafana.devhub.local guac.devhub.local registry.devhub.local minio.devhub.local`
2. Free ports 80 and 443, set `PROXY_ENABLED=true` and `DEVHUB_DOMAIN=devhub.local` in `.env`, then start again.
3. Trust Caddy's local CA: export `caddy/data/caddy/pki/authorities/local/root.crt` from the proxy container and import it into
   "Trusted Root Certification Authorities" (browsers) - or accept the browser warning.
Note: with `HOST_IP=localhost` the SSO issuer stays `http://localhost:8080/realms/csir`; the proxy hostnames are for the
portal, Grafana, registry and MinIO. Keep using the localhost URLs for SSO.

## Verify
```powershell
cd D:\CSIR\Projects\devhub
powershell -ExecutionPolicy Bypass -File .\scripts\devhub.ps1 scripts/test-mfa.py      # Keycloak forced TOTP -> Coder OIDC
powershell -ExecutionPolicy Bypass -File .\scripts\devhub.ps1 scripts/test-portal.py   # portal e2e (KVM checks SKIP)
# roadmap services (registry push + scan, Loki, Alertmanager, MinIO, Grafana, Prometheus; sections skip when their flag is off)
powershell -ExecutionPolicy Bypass -File .\scripts\devhub.ps1 scripts/test-roadmap.py
# brokered RDP needs websocket-client: keep it in a repo-local venv
python -m venv .venv; .\.venv\Scripts\python.exe -m pip install websocket-client
powershell -ExecutionPolicy Bypass -File .\scripts\devhub.ps1 scripts/bootstrap-coder.py --create admin/demo-desktop:ubuntu-desktop
$env:DOCKER_HOST = docker context inspect --format '{{.Endpoints.docker.Host}}'; .\.venv\Scripts\python.exe scripts\test-rdp.py demo-desktop
```
Historical PoC baseline on the Technical Lead's laptop (Windows 11, Docker Desktop 8 GB cap, 2026-11-24): test-mfa 5/5,
test-portal 43/43 (F5-F7, K1-K3 skipped: no KVM / no backup yet), test-rdp 5/5; stack + demo-ubuntu + demo-desktop
use ~2.7 GB of the 8 GB Docker Desktop VM.

For the current release, repeat applicable checks and record the results using the [upgrade and acceptance runbook](upgrade-acceptance.md).

Notes: Keycloak marks its cookies `Secure` on `http://localhost` (browsers accept that; the test scripts mimic it via
`scripts/devhub_testlib.py`). The first `start-desktop.ps1` run takes ~30 min (image builds); later runs ~3 min.

## Limits vs the server deployment
- No KVM/libvirt (VM and Windows templates), no public tunnel, no systemd backup timers (run `scripts/backup.sh` by hand
  through `devhub.ps1`, or schedule it with Windows Task Scheduler yourself).
- Single machine, laptop-sized: keep workspaces at 1-2 vCPU / 1-2 GB.
- Remove everything including data: `devhub.ps1 scripts/dc.sh down -v` (destructive), then delete `secrets\devhub.env`.
