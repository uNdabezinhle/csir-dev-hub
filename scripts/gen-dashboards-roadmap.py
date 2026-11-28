#!/usr/bin/env python3
"""Generates the roadmap Grafana dashboards:
  stack/grafana/dashboards/cost-usage.json      Cost & usage per project (portal billing export + live allocation metrics)
  stack/grafana/dashboards/audit-security.json  Audit & security (Loki: portal audit, Keycloak events, Guacamole, Coder, proxy)"""
import json, os
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "stack", "grafana", "dashboards")
PROM = {"type": "prometheus", "uid": "prometheus"}; LOKI = {"type": "loki", "uid": "loki"}

class Dash:
    def __init__(self): self.panels, self.y = [], 0
    def row(self, title):
        self.panels.append({"type": "row", "title": title, "collapsed": False, "gridPos": {"x": 0, "y": self.y, "w": 24, "h": 1}}); self.y += 1
    def p(self, title, typ, exprs, w=6, h=5, unit=None, legend=None, x=0, ds=PROM, instant=False, opts=None, desc=""):
        t = {"type": typ, "title": title, "description": desc, "datasource": ds, "gridPos": {"x": x, "y": self.y, "w": w, "h": h},
             "targets": [{"refId": chr(65 + i), "datasource": ds, "expr": e, "legendFormat": (legend[i] if legend else ""),
                          **({"instant": True, "format": "table"} if instant else {})} for i, e in enumerate(exprs)],
             "fieldConfig": {"defaults": {"unit": unit or "short"}, "overrides": []}, "options": opts or {}}
        if typ == "stat": t["options"] = {"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "value", **(opts or {})}
        if typ == "logs": t["options"] = {"showTime": True, "wrapLogMessage": True, "sortOrder": "Descending", "enableLogDetails": True}
        self.panels.append(t)
    def next(self, h): self.y += h

def write(name, uid, title, d, templating=None, tfrom="now-24h"):
    dash = {"uid": uid, "title": title, "tags": ["csir", "devhub", "roadmap"], "timezone": "browser", "schemaVersion": 39,
            "refresh": "1m", "time": {"from": tfrom, "to": "now"}, "panels": d.panels, "templating": {"list": templating or []}}
    json.dump(dash, open(os.path.join(OUT, name), "w"), indent=1); print("wrote", name)

# ---------------------------------------------------------------- Cost & usage
d = Dash(); P = 'project=~"$project"'
proj_var = [{"name": "project", "label": "Project", "type": "query", "datasource": PROM, "multi": True, "includeAll": True,
             "query": {"query": "label_values(devhub_billing_mtd_cost, project)", "refId": "P"}, "refresh": 2, "current": {"text": "All", "value": "$__all"}}]
d.row("Now")
d.p("Burn rate (all running workspaces)", "stat", [f"sum(devhub_project_cost_per_hour{{{P}}}) or vector(0)"], 5, unit="currencyZAR", x=0, desc="Allocation cost per hour (FinOps tier rates x vCPU/GB) of running workspaces")
d.p("Month-to-date cost", "stat", [f"sum(devhub_billing_mtd_cost{{{P}}}) or vector(0)"], 5, unit="currencyZAR", x=5, desc="Same numbers as Admin -> Billing / the CSV export")
d.p("Running workspaces", "stat", [f"sum(devhub_project_running_workspaces{{{P}}}) or vector(0)"], 4, x=10)
d.p("Idle > policy (running)", "stat", ["count(devhub_workspace_idle_minutes > scalar(devhub_idle_stop_minutes)) or vector(0)"], 5, x=14, desc="Running workspaces unused for longer than the portal idle-stop policy - candidates for auto-shutdown")
d.p("Requests pending approval", "stat", ['sum(devhub_requests{status="pending"}) or vector(0)'], 5, x=19); d.next(5)
d.row("Month to date per project (billing export)")
d.p("MTD cost by project + component", "barchart", [f"sum by (project, component) (devhub_billing_mtd_cost{{{P}}})"], 12, 9, "currencyZAR", x=0, instant=True,
    opts={"orientation": "horizontal", "stacking": "normal", "xField": "project"})
d.p("MTD running hours vs consumed CPU core-hours", "barchart", [f"sum by (project) (devhub_billing_mtd_running_hours{{{P}}})", f"sum by (project) (devhub_billing_mtd_cpu_core_hours_used{{{P}}})"],
    12, 9, x=12, instant=True, legend=["running h", "CPU core-h"], opts={"orientation": "horizontal", "xField": "project"}); d.next(9)
d.row("Trends")
d.p("Burn rate per project", "timeseries", [f"sum by (project) (devhub_project_cost_per_hour{{{P}}})"], 12, 8, "currencyZAR", ["{{project}}"], x=0)
d.p("MTD cost per project", "timeseries", [f"sum by (project) (devhub_billing_mtd_cost{{{P}}})"], 12, 8, "currencyZAR", ["{{project}}"], x=12); d.next(8)
d.p("Allocated vCPU per project", "timeseries", [f"sum by (project) (devhub_project_allocated_vcpu{{{P}}})"], 8, 8, legend=["{{project}}"], x=0)
d.p("Allocated memory per project", "timeseries", [f"sum by (project) (devhub_project_allocated_mem_gb{{{P}}})"], 8, 8, "decgbytes", ["{{project}}"], x=8)
d.p("Actual CPU used by workspaces (cAdvisor)", "timeseries", ['sum by (container_label_com_coder_workspace_name) (rate(container_cpu_usage_seconds_total{name=~"coder-.*"}[5m]))'], 8, 8, legend=["{{container_label_com_coder_workspace_name}}"], x=16); d.next(8)
d.row("Workspaces + licences")
d.p("Running workspaces: cost rate and idle time", "table", [f"devhub_workspace_cost_per_hour{{{P}}}", "devhub_workspace_idle_minutes"], 16, 9, x=0, instant=True)
d.p("Licence seats used / total", "bargauge", ["devhub_licence_seats_used", "devhub_licence_seats_total"], 8, 9, legend=["{{pool}} used", "{{pool}} total"], x=16); d.next(9)
write("cost-usage.json", "csir-devhub-cost", "CSIR Dev Hub - Cost & Usage", d, proj_var, "now-7d")

# ---------------------------------------------------------------- Audit & security
d = Dash()
d.row("Authentication")
d.p("Keycloak logins", "stat", ['sum(count_over_time({service="keycloak"} |~ "type=\\"LOGIN\\"" [$__range]))'], 6, ds=LOKI, x=0)
d.p("Keycloak failed logins", "stat", ['sum(count_over_time({service="keycloak"} |~ "type=\\"LOGIN_ERROR\\"" [$__range]))'], 6, ds=LOKI, x=6)
d.p("Portal denied actions", "stat", ['sum(count_over_time({log_type="audit", outcome="denied"} [$__range]))'], 6, ds=LOKI, x=12)
d.p("Admin events (Keycloak)", "stat", ['sum(count_over_time({service="keycloak"} |= "operationType=" [$__range]))'], 6, ds=LOKI, x=18); d.next(5)
d.p("Keycloak events by type", "timeseries", ['sum by (kc_type) (count_over_time({service="keycloak", log_type="security"} | regexp "type=\\"(?P<kc_type>[A-Z_]+)\\"" [5m]))'], 12, 8, legend=["{{kc_type}}"], ds=LOKI, x=0)
d.p("Failed logins by user / IP", "table", ['sum by (username, ipAddress) (count_over_time({service="keycloak"} |~ "type=\\"LOGIN_ERROR\\"" | regexp "username=\\"(?P<username>[^\\"]*)\\"" | regexp "ipAddress=\\"(?P<ipAddress>[^\\"]*)\\"" [$__range]))'], 12, 8, ds=LOKI, x=12, instant=True); d.next(8)
d.row("Portal audit trail")
d.p("Portal audit events by action", "timeseries", ['sum by (action) (count_over_time({log_type="audit"} | regexp "(?P<event>\\\\{\\"audit\\": true.*\\\\})" | line_format "{{.event}}" | json [5m]))'], 12, 8, legend=["{{action}}"], ds=LOKI, x=0)
d.p("Portal audit (who did what)", "logs", ['{log_type="audit"}'], 12, 8, ds=LOKI, x=12); d.next(8)
d.row("Remote access + workspaces")
d.p("Guacamole sessions (RDP/VNC)", "logs", ['{service="guacamole", log_type="security"}'], 12, 8, ds=LOKI, x=0)
d.p("Coder logins + builds", "logs", ['{service="coder", log_type="security"}'], 12, 8, ds=LOKI, x=12); d.next(8)
d.row("Edge")
d.p("Proxy responses by status", "timeseries", ['sum by (status) (count_over_time({log_type="access"} | json status="status" [5m]))'], 12, 8, legend=["{{status}}"], ds=LOKI, x=0)
d.p("Firing alerts", "table", ['ALERTS{alertstate="firing", alertname!="Watchdog"}'], 12, 8, x=12, instant=True); d.next(8)
write("audit-security.json", "csir-devhub-audit", "CSIR Dev Hub - Audit & Security", d)
