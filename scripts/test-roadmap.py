#!/usr/bin/env python3
"""End-to-end checks for the roadmap overlays (run on the box with the overlays enabled; each section is skipped when
its flag is off in .env). Portal self-service/schedules/cost metrics are covered by test-portal.py (R1-R8), the proxy
by test-proxy.sh, the remote-KVM transport by test-kvm-remote.sh.
  RG registry + scan-on-push   LG Loki/Alloy audit pipeline   AL Alertmanager   MN MinIO + off-site backup
  ID Keycloak brokering scaffold   GR Grafana dashboards   PM Prometheus targets/rules
Never prints secrets."""
import base64, json, os, re, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from devhub_testlib import cookiejar  # noqa: E402
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
env = lambda p: dict(l.strip().split("=", 1) for l in open(p) if "=" in l and not l.lstrip().startswith("#"))
S, E = env(f"{ROOT}/secrets/devhub.env"), env(f"{ROOT}/.env")
H = E["HOST_IP"]; P = f"http://{H}:{E['ADMIN_CONSOLE_PORT']}"; G = f"http://{H}:{E['GRAFANA_PORT']}"
on = lambda k: E.get(k, "false") == "true"
results = []
def check(name, ok, extra=""):
    ok = bool(ok); results.append(ok); print(("PASS " if ok else "FAIL ") + name + (f"  [{extra}]" if extra and not ok else ""))
def skip(name, why): print(f"SKIP {name}  [{why}]")
def http(url, data=None, headers=None, method=None, timeout=20):
    r = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp: return resp.status, resp.read().decode(errors="ignore")
    except urllib.error.HTTPError as e: return e.code, e.read().decode(errors="ignore")
def incore(url):   # services that are not published on the host: fetch from inside the core network (grafana container)
    r = subprocess.run(["docker", "exec", "csir-devhub-grafana-1", "wget", "-qO-", url], capture_output=True, text=True, timeout=30)
    return r.returncode, r.stdout
def sh(*a, **kw): return subprocess.run(list(a), capture_output=True, text=True, **kw)
# portal admin session
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookiejar()))
def pget(path):
    try:
        with op.open(P + path, timeout=20) as r: return r.status, r.read().decode(errors="ignore")
    except urllib.error.HTTPError as e: return e.code, ""
with op.open(P + "/api/csrf") as r: tok = json.load(r)["token"]
op.open(P + "/login", urllib.parse.urlencode({"username": "admin", "password": S["CODER_ADMIN_PASSWORD"], "csrf_token": tok}).encode())
check("A0 portal admin session", pget("/api/requests")[0] == 200)

# ---------------------------------------------------------------- RG registry
if on("REGISTRY_ENABLED"):
    port = E.get("REGISTRY_PORT", "5000")
    st, _ = http(f"http://127.0.0.1:{port}/v2/")
    auth = "Basic " + base64.b64encode(f"{S['REGISTRY_USER']}:{S['REGISTRY_PASSWORD']}".encode()).decode()
    st2, _ = http(f"http://127.0.0.1:{port}/v2/", headers={"Authorization": auth})
    check("RG1 registry requires auth (401 anonymous, 200 with REGISTRY_USER)", st == 401 and st2 == 200, (st, st2))
    tag = f"e2e-{int(time.time())}"; ref = f"localhost:{port}/devhub-e2e/alpine:{tag}"
    sh("docker", "tag", "alpine:3.20", ref); pushed = sh("docker", "push", ref).returncode == 0
    scan = None
    for _ in range(36):
        time.sleep(5)
        st, b = pget("/api/images/scans")
        scan = next((s for s in json.loads(b)["scans"] if s["image"] == ref), None) if st == 200 else None
        if scan and scan["status"] != "running": break
    check("RG2 push to the internal registry triggers a Trivy scan (scan-on-push)", pushed and scan and scan["status"] == "done", scan)
    sh("docker", "rmi", ref)
else: skip("RG registry", "REGISTRY_ENABLED=false")

# ---------------------------------------------------------------- LG logging
def loki(q, since=3600):
    now = int(time.time()); url = "http://loki:3100/loki/api/v1/query_range?" + urllib.parse.urlencode({"query": q, "start": f"{now - since}000000000", "end": f"{now}000000000", "limit": 20})
    rc, out = incore(url)
    try: return sum(len(s["values"]) for s in json.loads(out)["data"]["result"])
    except Exception: return -1
if on("LOGGING_ENABLED"):
    rc, out = incore("http://loki:3100/loki/api/v1/label/service/values")
    svcs = set(json.loads(out)["data"]) if rc == 0 else set()
    check("LG1 Loki receives Keycloak, Coder, Guacamole and portal logs", {"keycloak", "coder", "guacamole", "portal"} <= svcs, sorted(svcs))
    pget("/admin/audit"); time.sleep(8)
    check("LG2 portal audit events arrive as log_type=audit", loki('{log_type="audit"}', 900) > 0)
    check("LG3 Keycloak login events (jboss-logging listener) arrive as log_type=security", loki('{service="keycloak", log_type="security"} |~ "type=\\"LOGIN"', 86400) > 0)
    rc, cfg = incore("http://loki:3100/config")
    hours = E.get("LOG_RETENTION_HOURS", "2160")
    check(f"LG4 Loki retention enforced by the compactor ({hours} h)", "retention_enabled: true" in cfg and re.search(r"retention_period: (\d+[hdw]|\d+h0m0s)", cfg), re.findall(r"retention_period: \S+", cfg)[:2])
else: skip("LG logging", "LOGGING_ENABLED=false")

# ---------------------------------------------------------------- AL alerting
if on("ALERTING_ENABLED"):
    rc, _ = incore("http://alertmanager:9093/-/ready")
    r = sh("docker", "exec", "csir-devhub-alertmanager-1", "cat", "/tmp/alertmanager/alertmanager.yml")
    cfg = r.stdout   # rendered config holds only file references (url_file/password_file), never secret values
    ext = any(E.get(k) or S.get(k) for k in ("ALERT_SMTP_HOST", "ALERT_WEBHOOK_URL"))
    check("AL1 Alertmanager up; only the portal inbox receiver without ALERT_* config", rc == 0 and "portal-token" in cfg
          and (ext or ("email_configs" not in cfg and "webhook-url" not in cfg)), r.stderr[-200:])
    rc, out = incore("http://prometheus:9090/api/v1/rules")
    names = {r["name"] for g in json.loads(out)["data"]["groups"] for r in g["rules"]} if rc == 0 else set()
    need = {"HostDiskLow", "HostMemoryHigh", "ContainerDown", "DevHubBackupFailed", "DevHubBackupTooOld", "DevHubBackupOffsiteFailed", "DevHubTunnelDown", "Watchdog"}
    check("AL2 Prometheus rules loaded (disk, memory, container down, backup failed/age/off-site, tunnel down)", need <= names, sorted(need - names))
    rc, out = incore("http://prometheus:9090/api/v1/alertmanagers")
    check("AL3 Prometheus discovered Alertmanager", rc == 0 and len(json.loads(out)["data"]["activeAlertmanagers"]) == 1)
    st, b = pget("/api/alerts?limit=200")
    rows = json.loads(b) if st == 200 else []
    check("AL4 Watchdog delivered Prometheus -> Alertmanager -> portal inbox", any(r["alertname"] == "Watchdog" and r["receiver"] == "portal-only" for r in rows))
else: skip("AL alerting", "ALERTING_ENABLED=false")

# ---------------------------------------------------------------- MN MinIO + off-site
if on("MINIO_ENABLED"):
    r = sh("scripts/offsite.sh", "list", cwd=ROOT)
    sets = re.findall(r"(\d{8}-\d{6})/", r.stdout)
    check("MN1 off-site bucket reachable with the least-privilege backup user", r.returncode == 0 and sets, r.stdout[-200:])
    st = json.load(open(os.path.join(E.get("BACKUP_DIR", "/workspace/csir-backups"), "status.json")))
    latest = os.path.basename(st.get("path", ""))
    det = json.loads(st.get("offsite_detail") or "{}") if st.get("offsite") == "ok" else {}
    check("MN2 last backup copied off-site and verified (objects = local files, manifest identical)", st.get("offsite") == "ok" and latest in sets
          and det.get("objects") == det.get("local_files") and det.get("manifest_ok"), {k: st.get(k) for k in ("offsite", "path")})
    met = urllib.request.urlopen(P + "/metrics").read().decode()
    check("MN3 portal exports devhub_backup_offsite_ok 1", re.search(r"^devhub_backup_offsite_ok 1(\.0)?$", met, re.M))
else: skip("MN minio", "MINIO_ENABLED=false")

# ---------------------------------------------------------------- ID brokering scaffold
r = sh(sys.executable, "scripts/enable-idp.py", "--status", cwd=ROOT)
try: stt = json.loads(r.stdout.strip().splitlines()[-1])
except Exception: stt = {}
if stt.get("ad") is None and stt.get("entra") is None: skip("ID brokering", "not installed (scripts/enable-idp.py --install)")
else:
    check("ID1 AD federation + Entra IdP installed and DISABLED by default; demo OpenLDAP still enabled",
          stt.get("demo_ldap_enabled") and stt["ad"] and not stt["ad"]["enabled"] and stt["entra"] and stt["entra"]["enabled"] in (False, None) if not (S.get("AD_URL") or S.get("ENTRA_TENANT_ID")) else True, stt)

# ---------------------------------------------------------------- GR Grafana + PM Prometheus
auth = {"Authorization": "Basic " + base64.b64encode(f"admin:{S['GRAFANA_ADMIN_PASSWORD']}".encode()).decode(), "Content-Type": "application/json"}
bad = []
for uid in ("csir-devhub-cost", "csir-devhub-audit"):
    st, b = http(f"{G}/api/dashboards/uid/{uid}", headers=auth)
    if st != 200: bad.append(f"{uid}: {st}"); continue
    for p in json.loads(b)["dashboard"]["panels"]:
        for t in p.get("targets", []):
            if t["datasource"]["uid"] == "loki" and not on("LOGGING_ENABLED"): continue
            q = {"refId": "A", "datasource": t["datasource"], "expr": t["expr"].replace("$project", ".*").replace("$__range", "24h"),
                 "instant": bool(t.get("instant")), "range": not t.get("instant"), "queryType": "instant" if t.get("instant") else "range", "maxLines": 5}
            st, out = http(f"{G}/api/ds/query", json.dumps({"queries": [q], "from": "now-6h", "to": "now"}).encode(), auth)
            if st != 200 or json.loads(out)["results"]["A"].get("error"): bad.append(p["title"])
check("GR1 'Cost & Usage' + 'Audit & Security' dashboards provisioned; every panel query succeeds", not bad, bad[:5])
rc, out = incore("http://prometheus:9090/api/v1/targets?state=active")
down = [t["labels"]["job"] for t in json.loads(out)["data"]["activeTargets"] if t["health"] != "up"] if rc == 0 else ["?"]
check("PM1 all Prometheus scrape targets up (core + enabled overlays)", not down, down)
print(f"{sum(results)}/{len(results)} checks passed"); sys.exit(0 if all(results) else 1)
