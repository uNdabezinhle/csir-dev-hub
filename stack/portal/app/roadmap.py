"""Roadmap portal features (docs/roadmap.md):
  4. self-service requests (workspace / Windows licence) -> manager approval -> auto-provision -> TTL expiry + cleanup
  5. idle auto-shutdown: Coder template schedules (default TTL + activity bump) from policy.json, idle + cost metrics per
     project for Prometheus/Grafana (built on the billing export)
  6. registry scan-on-push: registry:2 notification webhook -> Trivy scan (remote mode) -> publish gate
  8. Alertmanager inbox: the portal is the always-on webhook receiver, so alerts are visible without e-mail/webhook config
  1. KVM-host gated catalog: VM templates that need a real KVM host are published only once a host is enrolled"""
import json, os, time, hmac, logging, threading, datetime as dt
from fastapi import FastAPI, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from . import db, rbac, coder, quotas, audit
from .config import POLICY
from .extensions import get as ext
from . import metrics as M
log = logging.getLogger("roadmap")

SCHEMA = """
CREATE TABLE IF NOT EXISTS access_requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, requester TEXT NOT NULL, project_id INTEGER,
  template TEXT, name TEXT, cpu INTEGER, mem_gb INTEGER, profile TEXT, pool TEXT, ttl_hours REAL, justification TEXT,
  status TEXT NOT NULL, approver TEXT, decided_at REAL, decision_note TEXT, workspace_id TEXT, seat_id INTEGER,
  created_at REAL, expires_at REAL, cleaned_at REAL, error TEXT);
CREATE TABLE IF NOT EXISTS alert_inbox (
  id INTEGER PRIMARY KEY AUTOINCREMENT, received_at REAL, status TEXT, alertname TEXT, severity TEXT, summary TEXT,
  labels TEXT, starts_at TEXT, receiver TEXT);
"""
ALERT_TOKEN = os.environ.get("ALERT_WEBHOOK_TOKEN", "")
REGISTRY_NOTIFY_TOKEN = os.environ.get("REGISTRY_NOTIFY_TOKEN", "")
KVM_HOST_URI = os.environ.get("KVM_HOST_URI", "")

def acfg():
    return {"require_approval_templates": [], "default_ttl_hours": 168, "max_ttl_hours": 720, "on_expiry": "delete",
            "override_user_quota": True, "allow_self_approval": False, **POLICY.get("approvals", {}), **(db.get_setting("approvals", {}) or {})}

def init_schema():
    with db.tx() as c: c.executescript(SCHEMA)

def init():
    init_schema()
    kvm_gate_catalog()
    threading.Thread(target=_loop, daemon=True, name="roadmap").start()

# ================================================================== 1. KVM-host gated catalog
def kvm_host_ready():
    """A real KVM host is enrolled (scripts/kvm-enrol-host.sh sets KVM_HOST_URI) -> Windows templates can be offered."""
    return bool(KVM_HOST_URI)

def kvm_requirement(template):
    """'kvm-host' (remote enrolled host only), 'kvm' (local libvirt or enrolled host) or None - from catalog.json."""
    from .config import CATALOG_SEED
    return next((i.get("requires") for i in CATALOG_SEED if i["template"] == template), None)

def kvm_publish_check(template):
    req = kvm_requirement(template)
    if req not in ("kvm-host", "kvm"): return True, ""
    if kvm_host_ready(): return True, ""
    if req == "kvm" and os.environ.get("KVM_ENABLED", "false").lower() == "true": return True, ""
    return False, ("no KVM host enrolled (scripts/kvm-enrol-host.sh sets KVM_HOST_URI)" if req == "kvm-host"
                   else "no KVM provider (local libvirt disabled and no enrolled host)")

def kvm_gate_catalog():
    """Catalog gate for KVM-backed templates: unpublished while no suitable KVM provider exists; re-published when one
    returns only if the gate itself unpublished it (a catalog manager's choice / an unpublished seed is never overridden).
    Manual publishing is blocked by kvm_publish_check() in the Images page."""
    for r in db.q("SELECT * FROM catalog"):
        if kvm_requirement(r["template"]) not in ("kvm-host", "kvm"): continue
        ready, why = kvm_publish_check(r["template"])
        if ready and r["published"] == 0 and r["updated_by"] == "kvm-gate": want = 1
        elif not ready and r["published"] == 1: want = 0
        else: continue
        with db.tx() as c: c.execute("UPDATE catalog SET published=?, updated_by=?, updated_at=? WHERE template=?", (want, "kvm-gate", time.time(), r["template"]))
        audit.log("kvm-gate", "catalog.publish" if want else "catalog.unpublish", r["template"],
                  {"kvm_host": KVM_HOST_URI.split("@")[-1] if kvm_host_ready() else None, "reason": why})

# ================================================================== 4. requests + approvals
def _user(username):
    r = db.one("SELECT * FROM users WHERE username=?", (username,))
    return dict(r, roles=json.loads(r["roles"])) if r else None

def can_decide(u, req):
    """hub-admin, or the owner of the request's project (project-owner role). No self-approval (separation of duties)."""
    if req["requester"] == u["username"] and not acfg().get("allow_self_approval"): return False
    if rbac.can(u, "*"): return True
    if req.get("project_id") and rbac.can(u, "projects.manage"):
        p = db.one("SELECT owner FROM projects WHERE id=?", (req["project_id"],))
        return bool(p and p["owner"] == u["username"])
    return False

def get_req(rid):
    r = db.one("SELECT * FROM access_requests WHERE id=?", (rid,))
    if not r: raise HTTPException(404, "no such request")
    return r

def create_request(u, kind, template="", name="", cpu=2, mem_gb=2, profile="dev", pool="", project_id=None, ttl_hours=None, justification="", client_ip=""):
    a = acfg(); ttl = float(ttl_hours or a["default_ttl_hours"])
    if ttl <= 0 or ttl > a["max_ttl_hours"]: raise ValueError(f"TTL must be between 1 and {a['max_ttl_hours']} hours")
    if not justification.strip(): raise ValueError("a business justification is required")
    if project_id:
        p = db.one("SELECT * FROM projects WHERE id=?", (project_id,))
        if not p: raise ValueError("unknown project")
    if kind == "workspace":
        from .main import catalog_items, allowed_profiles, NAME_RE
        item = next((i for i in catalog_items(u) if i["template"] == template), None)
        if not item: raise ValueError(f"template '{template}' is not in the published catalog")
        if profile not in allowed_profiles(u, item): raise ValueError(f"network profile '{profile}' not allowed for you on {template}")
        if not NAME_RE.match(name.strip().lower()): raise ValueError("name must be 3-32 chars: lowercase letters, digits, dashes")
        if db.one("SELECT 1 FROM access_requests WHERE requester=? AND name=? AND status IN ('pending','provisioned')", (u["username"], name.strip().lower())):
            raise ValueError(f"you already have an open request for '{name}'")
    elif kind == "licence":
        if not ext("licence").pool(pool): raise ValueError(f"unknown licence pool '{pool}'")
    else: raise ValueError("kind must be workspace|licence")
    with db.tx() as c:
        rid = c.execute("""INSERT INTO access_requests(kind,requester,project_id,template,name,cpu,mem_gb,profile,pool,ttl_hours,justification,status,created_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""", (kind, u["username"], project_id, template or None, (name or "").strip().lower() or None,
                           cpu, mem_gb, profile, pool or None, ttl, justification.strip(), "pending", time.time())).lastrowid
    audit.log(u["username"], "request.create", f"#{rid}", {"kind": kind, "template": template, "pool": pool, "ttl_hours": ttl, "project_id": project_id}, client_ip)
    return rid

def decide(u, rid, decision, note="", client_ip=""):
    r = get_req(rid)
    if r["status"] != "pending": raise ValueError(f"request #{rid} is {r['status']}, not pending")
    if not can_decide(u, r): raise PermissionError("only the project owner or a hub-admin may decide this request (no self-approval)")
    if decision == "reject":
        if not note.strip(): raise ValueError("a rejection needs a reason")
        with db.tx() as c: c.execute("UPDATE access_requests SET status='rejected', approver=?, decided_at=?, decision_note=? WHERE id=?", (u["username"], time.time(), note, rid))
        audit.log(u["username"], "request.reject", f"#{rid}", {"requester": r["requester"], "note": note}, client_ip); return get_req(rid)
    with db.tx() as c: c.execute("UPDATE access_requests SET status='approved', approver=?, decided_at=?, decision_note=? WHERE id=?", (u["username"], time.time(), note, rid))
    audit.log(u["username"], "request.approve", f"#{rid}", {"requester": r["requester"], "note": note}, client_ip)
    return fulfil(u, rid, client_ip)

def fulfil(approver, rid, client_ip=""):
    """Auto-provision an approved request in the requester's name; expiry = now + TTL."""
    r = get_req(rid); req_user = _user(r["requester"]); exp = time.time() + r["ttl_hours"] * 3600
    proj = db.one("SELECT * FROM projects WHERE id=?", (r["project_id"],)) if r["project_id"] else None
    try:
        if not req_user: raise ValueError(f"requester {r['requester']} no longer exists")
        if r["kind"] == "workspace":
            from .main import provision
            ws, _, _, _, _ = provision(req_user, r["template"], r["name"], r["cpu"], r["mem_gb"], r["profile"],
                                       str(r["project_id"] or ""), client_ip=client_ip, actor=approver["username"],
                                       skip_quota=acfg()["override_user_quota"], via_request=rid,
                                       ttl_ms=int(min(8, r["ttl_hours"]) * 3600 * 1000))
            seat = ext("licence").seat_for_ws(ws["id"])
            with db.tx() as c: c.execute("UPDATE access_requests SET status='provisioned', workspace_id=?, seat_id=?, expires_at=? WHERE id=?",
                                         (ws["id"], seat["id"] if seat else None, exp, rid))
        else:
            s = ext("licence").checkout(r["pool"], req_user, approver["username"], kind="manual", note=f"request #{rid} (expires {time.strftime('%Y-%m-%d %H:%M', time.localtime(exp))})", project=proj, ip=client_ip)
            with db.tx() as c: c.execute("UPDATE access_requests SET status='provisioned', seat_id=?, expires_at=? WHERE id=?", (s["id"], exp, rid))
        audit.log(approver["username"], "request.provision", f"#{rid}", {"kind": r["kind"], "expires_at": exp}, client_ip)
    except Exception as e:
        msg = getattr(e, "msg", None) or str(e)
        with db.tx() as c: c.execute("UPDATE access_requests SET status='failed', error=? WHERE id=?", (msg[:400], rid))
        audit.log(approver["username"], "request.provision", f"#{rid}", msg[:300], client_ip, "error")
    return get_req(rid)

def expire(rid, actor="request-ttl"):
    """Clean up an expired request: delete (or stop) its workspace and return its licence seat."""
    r = get_req(rid); a = acfg(); done = []
    if r["workspace_id"]:
        try:
            act = "delete" if a["on_expiry"] == "delete" else "stop"
            coder.build(r["workspace_id"], act); done.append(f"workspace {act}")
            if act == "delete":
                with db.tx() as c: c.execute("UPDATE workspaces SET deleted_at=? WHERE id=?", (time.time(), r["workspace_id"]))
        except Exception as e: done.append(f"workspace: {str(e)[:120]}")
    if r["seat_id"]:
        if ext("licence").release(actor, f"request #{rid} expired", seat_id=r["seat_id"]): done.append("licence seat returned")
    with db.tx() as c: c.execute("UPDATE access_requests SET status='expired', cleaned_at=? WHERE id=?", (time.time(), rid))
    audit.log(actor, "request.expire", f"#{rid}", {"requester": r["requester"], "actions": done})
    return done

def expire_due():
    return [(r["id"], expire(r["id"])) for r in db.q("SELECT id FROM access_requests WHERE status='provisioned' AND expires_at IS NOT NULL AND expires_at <= ?", (time.time(),))]

def visible_requests(u):
    if rbac.can(u, "*") or rbac.can(u, "audit.view"): return db.q("SELECT * FROM access_requests ORDER BY id DESC LIMIT 200")
    own = db.q("SELECT * FROM access_requests WHERE requester=? ORDER BY id DESC", (u["username"],))
    mine_p = [p["id"] for p in db.q("SELECT id FROM projects WHERE owner=?", (u["username"],))]
    extra = db.q(f"SELECT * FROM access_requests WHERE project_id IN ({','.join('?' * len(mine_p))}) AND requester<>? ORDER BY id DESC", (*mine_p, u["username"])) if mine_p else []
    return sorted(own + extra, key=lambda r: -r["id"])

# ================================================================== 5. template schedules (idle auto-shutdown)
def schedules():
    s = POLICY.get("schedules", {}); return {**s, **(db.get_setting("schedules", {}) or {})}

def apply_schedules(actor="portal"):
    """Push default TTL (autostop) + activity bump per template to Coder (OSS template settings). Workspaces created from
    then on inherit the TTL; activity (IDE, SSH, apps) extends it by the bump. The portal's reclaim loop additionally stops
    workspaces idle for idle_stop_minutes regardless of TTL (pinned demo workspaces are exempt)."""
    sc = schedules(); out = {}
    for t in coder.templates():
        cfg = {**sc.get("default", {}), **sc.get(t["name"], {})}
        if not cfg: continue
        body = {"default_ttl_ms": int(cfg.get("default_ttl_hours", 8) * 3600e3), "activity_bump_ms": int(cfg.get("activity_bump_hours", 1) * 3600e3)}
        try:
            coder.req("PATCH", f"/api/v2/templates/{t['id']}", json=body); out[t["name"]] = "ok"
        except Exception as e: out[t["name"]] = str(e)[:160]
    audit.log(actor, "schedule.apply", "coder templates", out)
    return out

def template_schedules():
    return [{"template": t["name"], "default_ttl_hours": round((t.get("default_ttl_ms") or 0) / 3600e3, 2),
             "activity_bump_hours": round((t.get("activity_bump_ms") or 0) / 3600e3, 2)} for t in coder.templates()]

# ================================================================== 5. cost / usage metrics
def _ts(s):
    try: return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception: return None

def backup_gauges(b):
    """status.json (scripts/backup.sh + restore.sh --verify) -> backup gauges used by the DevHubBackup* alerts."""
    ok = b.get("status") == "ok" and (b.get("verify") or {}).get("status", "ok") == "ok"
    last = b.get("last_success_epoch")
    if not last and b.get("status") == "ok":
        try: last = dt.datetime.strptime(b.get("finished_at", "")[:16], "%Y-%m-%d %H:%M").timestamp()
        except Exception: last = 0
    off = b.get("offsite"); off = off.get("status") if isinstance(off, dict) else off
    offsite = 1 if off == "ok" else (-1 if off in (None, "", "disabled") else (None if off == "running" else 0))
    M.BACKUP_OK.set(1 if ok else 0); M.BACKUP_LAST_OK.set(float(last or 0))
    if offsite is not None: M.BACKUP_OFFSITE_OK.set(offsite)
    M.BACKUP_MAX_AGE.set(float(os.environ.get("BACKUP_MAX_AGE_HOURS", "26")) * 3600)
    return {"ok": ok, "last": float(last or 0), "offsite": offsite}

def refresh_cost_metrics(with_billing=True):
    from .reclaim import policy as rp
    led = {r["id"]: r for r in db.q("SELECT * FROM workspaces WHERE deleted_at IS NULL")}
    projects = {p["id"]: p for p in db.q("SELECT * FROM projects")}
    for g in (M.PROJECT_COST_RATE, M.PROJECT_RUNNING, M.PROJECT_VCPU, M.PROJECT_MEM, M.WS_COST_RATE, M.WS_IDLE): g.clear()
    agg = {}; now = time.time()
    for ws in coder.workspaces():
        l = led.get(ws["id"]) or {}; p = projects.get(l.get("project_id")) or {}; pn = p.get("name") or "(no project)"
        a = agg.setdefault(pn, {"cc": p.get("cost_centre") or "", "n": 0, "cpu": 0, "mem": 0, "rate": 0.0})
        if coder.ws_status(ws) != "running": continue
        cpu, mem = l.get("cpu") or 0, l.get("mem_gb") or 0; rate = quotas.estimate(cpu, mem)["hourly"]
        a["n"] += 1; a["cpu"] += cpu; a["mem"] += mem; a["rate"] += rate
        name = f"{ws['owner_name']}/{ws['name']}"
        M.WS_COST_RATE.labels(name, ws["owner_name"], pn, ws["template_name"]).set(rate)
        last = _ts(ws.get("last_used_at") or "") or _ts(ws["latest_build"]["created_at"])
        if last: M.WS_IDLE.labels(name, ws["owner_name"], ws["template_name"]).set(round((now - last) / 60, 1))
    for pn, a in agg.items():
        M.PROJECT_COST_RATE.labels(pn, a["cc"]).set(round(a["rate"], 2)); M.PROJECT_RUNNING.labels(pn).set(a["n"])
        M.PROJECT_VCPU.labels(pn).set(a["cpu"]); M.PROJECT_MEM.labels(pn).set(a["mem"])
    M.IDLE_POLICY.set(rp()["idle_stop_minutes"])
    lic = ext("licence")
    for p in lic.pools(): M.LIC_USED.labels(p["id"]).set(p["used"]); M.LIC_TOTAL.labels(p["id"]).set(p["seats"])
    M.REQUESTS.clear()
    for r in db.q("SELECT kind, status, COUNT(*) n FROM access_requests GROUP BY kind, status"): M.REQUESTS.labels(r["kind"], r["status"]).set(r["n"])
    M.REQUESTS_EXPIRING.set(db.one("SELECT COUNT(*) n FROM access_requests WHERE status='provisioned' AND expires_at <= ?", (now + 86400,))["n"])
    backup_gauges(ext("backup").status())
    if with_billing:   # month-to-date from the billing export (same numbers as Admin -> Billing / CSV)
        start = dt.datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
        bill = ext("billing"); rows, _, _ = bill.usage(start, time.time())
        M.MTD_COST.clear(); M.MTD_HOURS.clear(); M.MTD_CPU_USED.clear()
        for g in bill.grouped(rows, "project"):
            for comp in ("compute", "storage", "licence"): M.MTD_COST.labels(g["project"], g["cost_centre"], comp).set(g[f"cost_{comp}"])
            M.MTD_HOURS.labels(g["project"]).set(g["running_hours"]); M.MTD_CPU_USED.labels(g["project"]).set(g["cpu_core_hours_used"])

def _loop():
    time.sleep(20)
    try: apply_schedules("portal-startup")
    except Exception as e: log.warning("schedules: %s", e)
    n = 0
    while True:
        try: expire_due()
        except Exception as e: log.warning("request expiry: %s", e)
        try: refresh_cost_metrics(with_billing=(n % 5 == 0))
        except Exception as e: log.warning("cost metrics: %s", e)
        n += 1; time.sleep(60)

# ================================================================== routes
def register(app, need, render, flash, ip):
    def back(url): return RedirectResponse(url, 303)

    @app.get("/requests", response_class=HTMLResponse)
    def requests_page(request: Request):
        u = need(request)
        from .main import catalog_items, user_projects
        rows = visible_requests(u)
        for r in rows: r["can_decide"] = r["status"] == "pending" and can_decide(u, r)
        return render(request, "requests.html", u, rows=rows, catalog=catalog_items(u), projects=user_projects(u),
                      pools=ext("licence").pools(), cfg=acfg(), now=time.time())

    @app.post("/requests")
    def requests_create(request: Request, kind: str = Form(...), template: str = Form(""), name: str = Form(""), cpu: int = Form(2),
                        memory: int = Form(2), profile: str = Form("dev"), pool: str = Form(""), project_id: str = Form(""),
                        ttl_hours: str = Form(""), justification: str = Form("")):
        u = need(request, "workspace.own")
        try:
            rid = create_request(u, kind, template, name, cpu, memory, profile, pool, int(project_id) if project_id else None,
                                 float(ttl_hours) if ttl_hours else None, justification, ip(request))
            flash(request, f"Request #{rid} submitted for approval")
        except Exception as e: flash(request, f"Request not submitted: {e}", "err")
        return back("/requests")

    @app.post("/requests/{rid}/{decision}")
    def requests_decide(request: Request, rid: int, decision: str, note: str = Form("")):
        u = need(request)
        if decision == "cancel":
            r = get_req(rid)
            if r["requester"] != u["username"] or r["status"] != "pending": raise HTTPException(403, "only the requester can cancel a pending request")
            with db.tx() as c: c.execute("UPDATE access_requests SET status='cancelled', decided_at=? WHERE id=?", (time.time(), rid))
            audit.log(u["username"], "request.cancel", f"#{rid}", ip=ip(request)); flash(request, f"Request #{rid} cancelled"); return back("/requests")
        if decision not in ("approve", "reject"): raise HTTPException(400)
        try:
            r = decide(u, rid, decision, note, ip(request))
            flash(request, f"Request #{rid}: {r['status']}" + (f" ({r['error']})" if r.get("error") else ""), "err" if r["status"] == "failed" else "ok")
        except PermissionError as e: raise HTTPException(403, str(e))
        except Exception as e: flash(request, str(e), "err")
        return back("/requests")

    @app.post("/admin/requests/{rid}/expire-now")
    def requests_expire_now(request: Request, rid: int):
        u = need(request, "*"); r = get_req(rid)
        if r["status"] != "provisioned": flash(request, f"request #{rid} is {r['status']}", "err"); return back("/requests")
        with db.tx() as c: c.execute("UPDATE access_requests SET expires_at=? WHERE id=?", (time.time(), rid))
        audit.log(u["username"], "request.expire.force", f"#{rid}", ip=ip(request))
        flash(request, f"Request #{rid} expired: " + ", ".join(expire(rid, u["username"]))); return back("/requests")

    @app.get("/api/requests")
    def api_requests(request: Request):
        u = need(request); return visible_requests(u)

    # ---------------------------------------------------------------- schedules / idle
    @app.get("/api/schedules")
    def api_schedules(request: Request):
        need(request, "workspace.view_all")
        from .reclaim import policy as rp
        return {"policy": schedules(), "coder_templates": template_schedules(), "portal_idle_stop_minutes": rp()["idle_stop_minutes"]}

    @app.post("/admin/schedules/apply")
    def schedules_apply(request: Request):
        u = need(request, "*"); r = apply_schedules(u["username"])
        flash(request, "Template schedules applied: " + ", ".join(f"{k}={v}" for k, v in r.items())); return back("/admin/reclaim")

    # ---------------------------------------------------------------- Alertmanager inbox
    # Machine-to-machine webhooks live in a mounted sub-app: bearer-token auth instead of the portal's session + CSRF.
    hooks = FastAPI(openapi_url=None)
    app.mount("/api/hooks", hooks)

    @hooks.post("/alerts")
    async def alerts_webhook(request: Request):
        tok = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
        if not ALERT_TOKEN or not hmac.compare_digest(tok, ALERT_TOKEN): raise HTTPException(401, "bad token")
        body = await request.json(); n = 0
        with db.tx() as c:
            for a in body.get("alerts", []):
                lb = a.get("labels", {})
                c.execute("INSERT INTO alert_inbox(received_at,status,alertname,severity,summary,labels,starts_at,receiver) VALUES (?,?,?,?,?,?,?,?)",
                          (time.time(), a.get("status"), lb.get("alertname"), lb.get("severity"), (a.get("annotations") or {}).get("summary", ""),
                           json.dumps(lb), a.get("startsAt"), body.get("receiver"))); n += 1
                M.ALERTS_RECEIVED.labels(lb.get("alertname", "?"), a.get("status", "?")).inc()
            c.execute("DELETE FROM alert_inbox WHERE id NOT IN (SELECT id FROM alert_inbox ORDER BY id DESC LIMIT 1000)")
        return {"stored": n}

    @app.get("/admin/alerts", response_class=HTMLResponse)
    def admin_alerts(request: Request):
        u = need(request, "health.view")
        return render(request, "admin_alerts.html", u, rows=db.q("SELECT * FROM alert_inbox ORDER BY id DESC LIMIT 200"),
                      am=os.environ.get("ALERTMANAGER_PUBLIC_URL", ""), receivers=os.environ.get("ALERT_RECEIVERS", "portal inbox"))

    @app.get("/api/alerts")
    def api_alerts(request: Request, limit: int = 50):
        need(request, "health.view"); return db.q("SELECT * FROM alert_inbox ORDER BY id DESC LIMIT ?", (limit,))

    # ---------------------------------------------------------------- registry scan-on-push
    @hooks.post("/registry")
    async def registry_events(request: Request):
        tok = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
        if not REGISTRY_NOTIFY_TOKEN or not hmac.compare_digest(tok, REGISTRY_NOTIFY_TOKEN): raise HTTPException(401, "bad token")
        from .extensions.scanner import REGISTRY_PUBLIC, policy as sp
        body = await request.json(); started = []
        for ev in body.get("events", []):
            M.REGISTRY_EVENTS.labels(ev.get("action", "?")).inc()
            t = ev.get("target", {}); tag = t.get("tag")
            if ev.get("action") != "push" or not tag or "manifest" not in (t.get("mediaType") or ""): continue
            image = f"{REGISTRY_PUBLIC}/{t['repository']}:{tag}"
            audit.log("registry", "registry.push", image, {"digest": t.get("digest"), "actor": (ev.get("actor") or {}).get("name")})
            if sp().get("scan_on_push", True):
                running = db.one("SELECT 1 FROM image_scans WHERE image=? AND image_id=? AND status IN ('running','done')", (image, t.get("digest")))
                if not running:
                    try: started.append(ext("scanner").start_scan(image, "registry-push"))
                    except Exception as e: log.warning("scan-on-push %s: %s", image, e)
        return {"scans_started": started}

    @app.get("/api/registry")
    def api_registry(request: Request):
        need(request, "images.view")
        from .extensions.scanner import registry_catalog, REGISTRY_URL
        if not REGISTRY_URL: return {"enabled": False, "repositories": []}
        cat = registry_catalog(); sc = ext("scanner")
        for r in cat:
            for t in r["tags"]:
                s = sc.scan(t["image"]); t["scan"] = {k: s.get(k) for k in ("id", "status", "critical", "high", "medium", "low", "image_id")}
                t["gate"] = sc.gate(t["image"])
        return {"enabled": True, "repositories": cat}
