# Audit and security log pipeline: Loki + Alloy (roadmap item 7)

`docker-compose.logging.yml` (`LOGGING_ENABLED=true`) adds **Loki** (single binary, filesystem/TSDB) and **Grafana
Alloy**. Both are internal only; Grafana queries Loki through the provisioned `loki` datasource.

- Alloy discovers containers via the Docker socket (read-only) and attaches the label `service` (compose service).
  It classifies each line as `log_type`:
  - `audit`: portal JSON audit records (`app/audit.py` writes one JSON line per audited action: actor, action, target, result)
  - `security`: Keycloak events (LOGIN, LOGIN_ERROR, UPDATE_TOTP and so on, from the `jboss-logging` event listener that
    `bootstrap-identity.py` enables; admin events too), Coder audit lines, and Guacamole connection events
  - `access`: Caddy JSON access logs
  - `app`: everything else
- **Retention:** `LOG_RETENTION_HOURS` (default 2160 h = 90 days), enforced by the Loki compactor
  (`retention_enabled: true`). Older chunks are deleted. Queries cannot look back further than the retention.
- **Dashboard:** Grafana "CSIR Dev Hub - Audit & Security": logins and failed logins, MFA enrolments, admin actions,
  portal audit trail, RDP sessions, proxy 4xx/5xx, and a raw security-log panel.

## POPIA note

These logs contain personal information: usernames, IP addresses and timestamps of logins and actions. Under POPIA:

- **Purpose (s13) and minimality (s10):** the logs are kept only for security monitoring, incident response and the audit
  obligations of the Dev Hub. They do not contain workspace content, keystrokes or source code. The Keycloak event listener does
  not log credentials, and the portal audit records only identifiers.
- **Retention (s14):** 90 days by default, then deleted automatically by the compactor. Set `LOG_RETENTION_HOURS` to the period
  that CSIR's records-management policy and the information officer approve. Do not extend it ad hoc.
- **Security safeguards (s19):** Loki has no host port. Access is through Grafana only (admin; give the auditor role access by Grafana team/folder permission if wanted), and the log volume should sit on an encrypted disk. `backup.sh` does not copy
  the Loki volume, so logs are not sent off-site.
- **Data-subject access/correction (s23-25):** a user's records can be found with `{service=~".+"} |= "<username>"`.
  Deleting them before retention requires the Loki delete API (`delete_request_store` is configured).
- Inform users in the Dev Hub acceptable-use notice that sign-ins and administrative actions are logged for security.

## Verify

`scripts/test-roadmap.py` LG1-LG4: all services present, audit events, Keycloak LOGIN events, retention configured. GR1
also checks that every Audit & Security panel query succeeds. Result on the PoC box (2026-11-28): all pass.
