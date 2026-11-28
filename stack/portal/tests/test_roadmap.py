"""Roadmap features: access requests + approvals + TTL cleanup, webhooks, KVM-gated catalog, quota override."""
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

if "PORTAL_CONFIG_DIR" not in os.environ:   # standalone run (test_provisioning.py sets the same sandbox up)
    _sandbox = tempfile.mkdtemp()
    _portal = Path(__file__).resolve().parents[1]
    shutil.copytree(_portal / "config", Path(_sandbox) / "config")
    if not (Path(_sandbox) / "config" / "roles.json").exists():
        shutil.copyfile(_portal.parents[1] / "identity" / "roles.json", Path(_sandbox) / "config" / "roles.json")
    os.environ["PORTAL_CONFIG_DIR"] = str(Path(_sandbox) / "config")
    os.environ["PORTAL_DATA_DIR"] = str(Path(_sandbox) / "data")

from fastapi.testclient import TestClient

from app import db, main, provisioning, roadmap
from app.extensions import get as ext


def setUpModule():
    try: db._conn.execute("SELECT 1")
    except Exception:
        db.DB_PATH.parent.mkdir(parents=True, exist_ok=True); db._conn = db.connect()   # test_provisioning's tearDownModule closes the shared connection


def users():
    with db.tx() as c:
        for u, roles in (("eng", ["engineer"]), ("owner", ["project-owner"]), ("admin2", ["hub-admin"]), ("other", ["project-owner"])):
            c.execute("INSERT OR REPLACE INTO users(username,email,full_name,auth_source,roles,created_at) VALUES (?,?,?,?,?,?)",
                      (u, f"{u}@csir.local", u, "local", json.dumps(roles), time.time()))
        c.execute("DELETE FROM projects")
        c.execute("INSERT INTO projects(id,name,owner,cost_centre,max_workspaces,max_cpu,max_mem_gb,created_at) VALUES (1,'p1','owner','CC1',5,10,20,0)")
        c.execute("INSERT OR IGNORE INTO project_members VALUES (1,'eng')")


def U(name): return roadmap._user(name)


class AccessRequestTests(unittest.TestCase):
    def setUp(self):
        db.init(); ext("licence").init(); roadmap.init_schema()
        with db.tx() as c:
            for t in ("access_requests", "licence_seats", "workspaces", "workspace_requests", "alert_inbox"):
                c.execute(f"DELETE FROM {t}")
        users()

    def new_ws_request(self, **kw):
        args = dict(kind="workspace", template="ubuntu-server", name="big-box", cpu=4, mem_gb=8, profile="dev",
                    project_id=1, ttl_hours=2, justification="model training")
        args.update(kw)
        return roadmap.create_request(U("eng"), **args)

    def test_validation(self):
        with self.assertRaises(ValueError): self.new_ws_request(justification=" ")
        with self.assertRaises(ValueError): self.new_ws_request(ttl_hours=10_000)
        with self.assertRaises(ValueError): self.new_ws_request(template="no-such-template")
        with self.assertRaises(ValueError): self.new_ws_request(name="Bad Name!")
        rid = self.new_ws_request()
        with self.assertRaises(ValueError): self.new_ws_request()   # duplicate open request
        self.assertEqual(roadmap.get_req(rid)["status"], "pending")

    def test_who_may_decide(self):
        rid = self.new_ws_request(); r = roadmap.get_req(rid)
        self.assertFalse(roadmap.can_decide(U("eng"), r))      # no self-approval
        self.assertFalse(roadmap.can_decide(U("other"), r))    # owns a different (no) project
        self.assertTrue(roadmap.can_decide(U("owner"), r))     # project owner
        self.assertTrue(roadmap.can_decide(U("admin2"), r))    # hub-admin
        with self.assertRaises(PermissionError): roadmap.decide(U("eng"), rid, "approve")

    def test_reject_needs_reason(self):
        rid = self.new_ws_request()
        with self.assertRaises(ValueError): roadmap.decide(U("owner"), rid, "reject", "")
        self.assertEqual(roadmap.decide(U("owner"), rid, "reject", "no budget")["status"], "rejected")
        with self.assertRaises(ValueError): roadmap.decide(U("owner"), rid, "approve")   # no longer pending

    def test_approve_provisions_then_expiry_cleans_up(self):
        rid = self.new_ws_request()
        ws = {"id": "ws-1", "owner_name": "eng", "name": "big-box"}
        with patch("app.main.provision", return_value=(ws, {}, 4, 8, "dev")) as prov:
            r = roadmap.decide(U("owner"), rid, "approve", "ok")
        self.assertEqual(r["status"], "provisioned"); self.assertEqual(r["workspace_id"], "ws-1")
        kw = prov.call_args.kwargs
        self.assertEqual(kw["actor"], "owner"); self.assertEqual(kw["via_request"], rid); self.assertTrue(kw["skip_quota"])
        self.assertAlmostEqual(r["expires_at"], time.time() + 2 * 3600, delta=60)
        self.assertEqual(roadmap.expire_due(), [])   # not due yet
        with db.tx() as c: c.execute("UPDATE access_requests SET expires_at=? WHERE id=?", (time.time() - 1, rid))
        with patch("app.coder.build") as build:
            done = roadmap.expire_due()
        build.assert_called_once_with("ws-1", "delete")
        self.assertEqual(done[0][0], rid); self.assertEqual(roadmap.get_req(rid)["status"], "expired")

    def test_failed_provisioning_is_recorded(self):
        rid = self.new_ws_request()
        with patch("app.main.provision", side_effect=main.ProvisionDenied("quota", "Quota exceeded: project 'p1' vCPU")):
            r = roadmap.decide(U("admin2"), rid, "approve")
        self.assertEqual(r["status"], "failed"); self.assertIn("project", r["error"])

    def test_licence_request_checks_out_and_returns_seat(self):
        lic = ext("licence"); before = lic.used("windows-eval")
        rid = roadmap.create_request(U("eng"), "licence", pool="windows-eval", project_id=1, ttl_hours=1, justification="test lab")
        r = roadmap.decide(U("owner"), rid, "approve")
        self.assertEqual(r["status"], "provisioned", r["error"]); self.assertEqual(lic.used("windows-eval"), before + 1)
        roadmap.expire(rid)
        self.assertEqual(lic.used("windows-eval"), before); self.assertEqual(roadmap.get_req(rid)["status"], "expired")

    def test_approval_overrides_personal_quota_not_project_budget(self):
        with db.tx() as c: c.execute("INSERT OR REPLACE INTO user_quotas VALUES ('eng',1,1,1,'')")
        user = U("eng")
        self.assertTrue(provisioning.reserve(user, "q1", "ubuntu-server", "dev", 2, 2, None, "r1"))
        self.assertEqual(provisioning.reserve(user, "q2", "ubuntu-server", "dev", 2, 2, None, "r2", skip_personal_quota=True), [])
        project = db.one("SELECT * FROM projects WHERE id=1")
        v = provisioning.reserve(user, "q3", "ubuntu-server", "dev", 64, 2, project, "r3", skip_personal_quota=True)
        self.assertTrue(v and v[0].startswith("project "))


class BackupGaugeTests(unittest.TestCase):
    def test_backup_status_to_gauges(self):
        g = roadmap.backup_gauges({"status": "ok", "last_success_epoch": "1795884442", "offsite": "ok", "verify": {"status": "ok"}})
        self.assertEqual(g, {"ok": True, "last": 1795884442.0, "offsite": 1})
        self.assertEqual(roadmap.backup_gauges({"status": "ok", "offsite": "failed"})["offsite"], 0)
        self.assertEqual(roadmap.backup_gauges({"status": "ok", "offsite": "disabled"})["offsite"], -1)
        self.assertEqual(roadmap.backup_gauges({"status": "ok"})["offsite"], -1)
        self.assertFalse(roadmap.backup_gauges({"status": "ok", "verify": {"status": "failed"}})["ok"])
        self.assertEqual(roadmap.backup_gauges({"status": "unknown"})["last"], 0.0)
        self.assertGreater(roadmap.backup_gauges({"status": "ok", "finished_at": "2026-11-28 18:47 SAST"})["last"], 0)


class HookAndGateTests(unittest.TestCase):
    def setUp(self):
        db.init(); ext("scanner").init(); roadmap.init_schema()
        self.client = TestClient(main.app)

    def test_alert_webhook_requires_token_and_stores(self):
        body = {"receiver": "default", "alerts": [{"status": "firing", "labels": {"alertname": "HostDiskLow", "severity": "warning"},
                                                    "annotations": {"summary": "disk"}, "startsAt": "2026-11-28T10:00:00Z"}]}
        with patch.object(roadmap, "ALERT_TOKEN", "t0k3n"):
            self.assertEqual(self.client.post("/api/hooks/alerts", json=body).status_code, 401)
            r = self.client.post("/api/hooks/alerts", json=body, headers={"Authorization": "Bearer t0k3n"})
        self.assertEqual(r.json(), {"stored": 1})
        self.assertEqual(db.one("SELECT alertname FROM alert_inbox ORDER BY id DESC LIMIT 1")["alertname"], "HostDiskLow")

    def test_registry_push_starts_scan(self):
        ev = {"events": [{"action": "push", "target": {"mediaType": "application/vnd.oci.image.manifest.v1+json",
              "repository": "team/app", "tag": "1.0", "digest": "sha256:" + "a" * 64}, "actor": {"name": "devhub-ci"}},
                         {"action": "pull", "target": {"repository": "team/app", "tag": "1.0"}}]}
        with patch.object(roadmap, "REGISTRY_NOTIFY_TOKEN", "r3g"), patch.object(ext("scanner"), "start_scan", return_value=42) as scan:
            self.assertEqual(self.client.post("/api/hooks/registry", json=ev).status_code, 401)
            r = self.client.post("/api/hooks/registry", json=ev, headers={"Authorization": "Bearer r3g"})
        self.assertEqual(r.json()["scans_started"], [42]); scan.assert_called_once()
        self.assertTrue(scan.call_args.args[0].endswith("/team/app:1.0"))

    def test_kvm_gate(self):
        db.init()
        pub = lambda t: db.one("SELECT published FROM catalog WHERE template=?", (t,))["published"]
        remote = "qemu+ssh://provisioner@kvm01/system"
        def gate(uri, local):
            with patch.object(roadmap, "KVM_HOST_URI", uri), patch.dict(os.environ, {"KVM_ENABLED": local}): roadmap.kvm_gate_catalog()
        def check(uri, local, t):
            with patch.object(roadmap, "KVM_HOST_URI", uri), patch.dict(os.environ, {"KVM_ENABLED": local}): return roadmap.kvm_publish_check(t)[0]
        self.assertEqual(roadmap.kvm_requirement("windows11-kvm"), "kvm-host"); self.assertEqual(roadmap.kvm_requirement("windows-kvm"), "kvm")
        self.assertFalse(check("", "true", "windows11-kvm")); self.assertTrue(check(remote, "false", "windows11-kvm"))
        self.assertTrue(check("", "true", "windows-kvm")); self.assertFalse(check("", "false", "windows-kvm"))
        self.assertTrue(check("", "false", "ubuntu-server"))
        with db.tx() as c: c.execute("UPDATE catalog SET published=1, updated_by='admin' WHERE template IN ('windows11-kvm','windows-kvm')")
        gate("", "true")      # local libvirt only: Windows 11 desktop hidden, legacy windows-kvm stays
        self.assertEqual((pub("windows11-kvm"), pub("windows-kvm")), (0, 1))
        gate(remote, "false")  # host enrolled: the gate restores what it hid
        self.assertEqual((pub("windows11-kvm"), pub("windows-kvm")), (1, 1))
        with db.tx() as c: c.execute("UPDATE catalog SET published=0, updated_by='seed' WHERE template='windows11-kvm'")
        gate(remote, "false")  # never publishes an item the gate did not hide
        self.assertEqual(pub("windows11-kvm"), 0)
        gate("", "false")
        self.assertEqual(pub("windows-kvm"), 0)

    def test_manual_publish_blocked_without_kvm(self):
        with patch.object(roadmap, "KVM_HOST_URI", ""):
            ok, why = roadmap.kvm_publish_check("windows11-kvm")
        self.assertFalse(ok); self.assertIn("kvm-enrol-host", why)

if __name__ == "__main__":
    unittest.main()
