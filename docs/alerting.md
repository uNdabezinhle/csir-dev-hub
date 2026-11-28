# Alerting: Prometheus rules + Alertmanager (roadmap item 8)

`docker-compose.alerting.yml` (`ALERTING_ENABLED=true`) adds Alertmanager (127.0.0.1:9093). Prometheus finds it by
DNS and loads `stack/prometheus/alerts.yml`.

## Rules (14)

Host disk low / memory high / CPU saturated, ContainerDown (core services), scrape target down, Coder/Keycloak/portal
down, **DevHubBackupFailed**, **DevHubBackupTooOld** (> `BACKUP_MAX_AGE_HOURS`, default 26 h), **DevHubBackupOffsiteFailed**,
**DevHubTunnelDown** (only if the Pinggy tunnel runs, via the node-exporter textfile `tunnel.prom`), LicencePoolExhausted,
RequestsAwaitingApproval (pending > 24 h), and **Watchdog** (always firing, proves the pipeline end to end).

## Receivers: nothing leaves the box without configuration

`stack/alertmanager/render.sh` builds the config at container start:

| Receiver | When |
|---|---|
| Portal alert inbox (`/api/hooks/alerts`, bearer `ALERT_WEBHOOK_TOKEN`) -> **Admin -> Alerts** | always |
| E-mail | only if `ALERT_SMTP_HOST`, `ALERT_SMTP_FROM` and `ALERT_EMAIL_TO` are set in `secrets/devhub.env` (optionally `ALERT_SMTP_USER`/`ALERT_SMTP_PASSWORD`) |
| Generic webhook (Teams/Slack/PagerDuty bridge) | only if `ALERT_WEBHOOK_URL` is set |

Watchdog is routed to the portal inbox only. Secrets are written to files inside the container (`url_file`,
`auth_password_file`), so they never appear in the rendered YAML or in the `/api/v2/status` output. Re-create the container after changing ALERT_*:
`./scripts/dc.sh up -d alertmanager`.

## Verify

`scripts/test-roadmap.py` AL1-AL4: portal-only receivers without config, all rules loaded, Alertmanager discovered,
Watchdog in the portal inbox. Result on the PoC box (2026-11-28): all pass. E-mail and webhook delivery are **untested** because no SMTP
server or webhook URL was provided.
