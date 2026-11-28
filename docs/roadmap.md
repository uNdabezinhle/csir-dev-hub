# Roadmap feature status (the 10 recommended gaps)

Status as of 2026-11-28 on the PoC box. **Verified** = exercised end to end by a test or live check. **Built, untested** = implemented and
validated statically but cannot be exercised here. **Blocked** = needs an external input, listed in the last column.

| # | Feature | Status | Enable | Doc | Unblocked by |
|---|---|---|---|---|---|
| 1 | KVM host readiness (qemu+ssh enrol, catalog gating, Win11 template) | Transport **verified** (test-kvm-remote 4/4), gating verified by unit tests. Real Windows VM **blocked** | `scripts/kvm-enrol-host.sh` | [kvm-remote.md](kvm-remote.md) | KVM-capable host over SSH, Windows 11 golden image, KMS/AD |
| 2 | Reverse proxy + TLS (Caddy) | **Verified** (test-proxy 8/8, internal CA). Real-domain ACME untested | `PROXY_ENABLED=true` | [reverse-proxy.md](reverse-proxy.md) | A real domain + DNS (for ACME) |
| 3 | Keycloak AD / Entra brokering | Scaffold installed, **disabled** by default, demo LDAP verified unaffected. AD/Entra login **blocked** | `scripts/enable-idp.py` | [identity-brokering.md](identity-brokering.md) | AD bind account + LDAPS URL, or Entra app registration; group names/IDs |
| 4 | Requests, approvals, auto-provision, TTL cleanup | **Verified** (unit tests + test-portal R1-R8) | built in | [requests-approvals.md](requests-approvals.md) | - |
| 5 | Idle auto-shutdown + cost dashboards/metrics | **Verified** (template schedules, metrics, dashboard queries) | built in | [requests-approvals.md](requests-approvals.md) | - |
| 6 | Registry with scan-on-push | **Verified** (auth, push -> Trivy scan) | `REGISTRY_ENABLED=true` | [registry.md](registry.md) | - |
| 7 | Loki + Alloy audit pipeline, retention, dashboard, POPIA note | **Verified** | `LOGGING_ENABLED=true` | [logging-audit.md](logging-audit.md) | CSIR records-management retention decision |
| 8 | Alertmanager + rules | Rules, inbox and Watchdog **verified**. E-mail/webhook receivers **untested** (nothing sent without config) | `ALERTING_ENABLED=true` | [alerting.md](alerting.md) | SMTP server or webhook URL |
| 9 | Templates: Jupyter (GPU optional), .NET+Java, embedded/ARM, Windows 11 KVM | Jupyter CPU, .NET+Java, ARM **verified**. GPU **untested**; Win11 **blocked** (gated) | `scripts/gen-templates.py` | [templates-roadmap.md](templates-roadmap.md) | NVIDIA GPU host; item 1 inputs |
| 10 | Scale-out: k3s/Helm Coder + CloudNativePG, MinIO, S3 off-site backup | MinIO + off-site backup + restore from S3 **verified**. k8s artifacts **built, untested** (schema/Helm-validated) | `MINIO_ENABLED=true`; `deploy/k8s/` | [scale-out.md](scale-out.md), [backup.md](backup.md) | A k3s cluster (3 nodes), DNS, issuer |

## Tests

| Suite | Command |
|---|---|
| Portal unit tests | `cd stack/portal && python -m unittest discover -s tests` |
| Portal e2e (incl. R1-R8) | `scripts/test-portal.py` |
| MFA / RDP | `scripts/test-mfa.py`, `scripts/test-rdp.py` |
| Proxy | `scripts/test-proxy.sh` |
| Registry, logging, alerting, MinIO, IdP, dashboards, Prometheus | `scripts/test-roadmap.py` |
| Remote KVM transport | `scripts/test-kvm-remote.sh` |
| Scale-out manifests | `deploy/k8s/validate.sh` |

## New endpoints and ports

Proxy 80/443 (portal, coder, sso, grafana, guac, registry, minio `.devhub.local`), registry 127.0.0.1:5000, MinIO S3 127.0.0.1:9000,
Alertmanager 127.0.0.1:9093, Loki/Alloy internal only. Portal: `/requests`, `/admin/alerts`, `/api/hooks/alerts`, `/api/hooks/registry`.
