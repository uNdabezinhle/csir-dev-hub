"""Append-only audit trail (who did what, to what, outcome). Viewable by hub-admins and auditors; CSV export."""
import time, json, logging
from . import db
from .metrics import AUDIT_EVENTS

def log(actor, action, target="", detail=None, ip="", outcome="ok"):
    with db.tx() as c:
        c.execute("INSERT INTO audit(ts, actor, action, target, detail, ip, outcome) VALUES (?,?,?,?,?,?,?)",
                  (time.time(), actor or "-", action, target, json.dumps(detail) if isinstance(detail, (dict, list)) else (detail or ""), ip, outcome))
    AUDIT_EVENTS.labels(action=action, outcome=outcome).inc()
    # one JSON line per event on stdout -> Loki (roadmap 7: audit/security log pipeline, retention per POPIA policy)
    _stream.info(json.dumps({"audit": True, "actor": actor or "-", "action": action, "target": target, "outcome": outcome, "ip": ip,
                             "detail": detail if isinstance(detail, (dict, list)) else (detail or "")}, default=str))

_stream = logging.getLogger("audit")

def recent(limit=200, actor=None, action=None):
    sql, args = "SELECT * FROM audit WHERE 1=1", []
    if actor: sql += " AND actor=?"; args.append(actor)
    if action: sql += " AND action LIKE ?"; args.append(action + "%")
    sql += " ORDER BY id DESC LIMIT ?"; args.append(limit)
    return db.q(sql, args)
