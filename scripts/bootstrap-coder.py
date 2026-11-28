#!/usr/bin/env python3
"""Idempotent Coder bootstrap without a host coder CLI (used by scripts/start.sh on Docker Desktop / fresh hosts).
  1. creates the first Coder user (admin / CODER_ADMIN_EMAIL / CODER_ADMIN_PASSWORD) if none exists
  2. mints a long-lived portal service token into secrets/devhub.env (CODER_SESSION_TOKEN) if missing/invalid
  3. --push TEMPLATE...   pushes templates/<name> with the coder CLI *inside* the coder container (skips a template
                          whose workspace image is not built locally)
     --variable k=v (repeatable) sets Terraform variables; VM templates (ubuntu-vm, windows-kvm, windows11-kvm) get
                          libvirt_uri=<KVM_HOST_URI + key params> + domain_type=kvm automatically when a remote KVM host
                          is enrolled (KVM_REMOTE_ENABLED=true, scripts/kvm-enrol-host.sh)
  4. --create OWNER/NAME:TEMPLATE  creates a workspace with the template defaults if it does not exist
Never prints secrets."""
import json, os, subprocess, sys, time, urllib.request, urllib.error
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SECRETS = f"{ROOT}/secrets/devhub.env"
def envfile(p):
    d = {}
    for l in open(p):
        l = l.strip()
        if l and not l.startswith("#") and "=" in l: k, v = l.split("=", 1); d[k] = v
    return d
S = envfile(SECRETS); E = envfile(f"{ROOT}/.env")
CODER = f"http://127.0.0.1:{E.get('CODER_PORT', '3000')}"
CONTAINER = f"{E.get('COMPOSE_PROJECT_NAME', 'csir-devhub')}-coder-1"
IMAGES = {"ubuntu-server": "csir-devhub/ubuntu-server:24.04", "ubuntu-desktop": "csir-devhub/ubuntu-desktop:24.04",
          "kali": "csir-devhub/kali:rolling", "jupyter": "csir-devhub/jupyter:24.04",
          "dotnet-java": "csir-devhub/dotnet-java:24.04", "embedded-arm": "csir-devhub/embedded-arm:24.04"}
VM_TEMPLATES = {"ubuntu-vm", "windows-kvm", "windows11-kvm"}
VARIABLES = []   # --variable k=v


def template_variables(name):
    v = list(VARIABLES)
    uri = E.get("KVM_HOST_URI", "")
    if name in VM_TEMPLATES and E.get("KVM_REMOTE_ENABLED") == "true" and uri and not any(x.startswith("libvirt_uri=") for x in v):
        k = "/home/coder/.ssh/kvm"
        v += [f"libvirt_uri={uri}?keyfile={k}/id_ed25519&knownhosts={k}/known_hosts", "domain_type=kvm"]
    elif name == "windows11-kvm" and not any(x.startswith("libvirt_uri=") for x in v):
        v += ["libvirt_uri=qemu+tcp://libvirt/system"]   # not enrolled: pushed for review only (catalog-gated, builds need a host)
    return [a for x in v for a in ("--variable", x)]
PILOT_TEMPLATE = "ubuntu-server-pilot"


def pilot_source():
    overlay = os.path.join(ROOT, "templates", PILOT_TEMPLATE, "pilot.auto.tfvars.json")
    catalog = os.path.join(ROOT, "stack", "portal", "config", "catalog.json")
    with open(overlay, encoding="utf-8") as f:
        pinned = json.load(f)["workspace_image_id"]
    with open(catalog, encoding="utf-8") as f:
        item = next(i for i in json.load(f)["items"] if i["template"] == PILOT_TEMPLATE)
    if pinned != item["pinned_image_id"]:
        raise RuntimeError("Pilot template image ID does not match the catalog")
    return overlay, item["image"], pinned

def req(method, path, body=None, tok=None):
    h = {"Content-Type": "application/json"}
    if tok: h["Coder-Session-Token"] = tok
    r = urllib.request.Request(CODER + path, method=method, headers=h, data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            t = resp.read(); return resp.status, (json.loads(t) if t else {})
    except urllib.error.HTTPError as e:
        return e.code, {}

def set_secret(key, val):
    lines = open(SECRETS).read().splitlines(); found = False
    for i, l in enumerate(lines):
        if l.startswith(key + "="): lines[i] = f"{key}={val}"; found = True
    if not found: lines.append(f"{key}={val}")
    open(SECRETS, "w", newline="\n").write("\n".join(lines) + "\n")
    try: os.chmod(SECRETS, 0o600)
    except OSError: pass
    S[key] = val

def first_user():
    if req("GET", "/api/v2/users/first")[0] == 200: print("Coder: first user exists"); return
    st, _ = req("POST", "/api/v2/users/first", {"email": S["CODER_ADMIN_EMAIL"], "username": "admin", "name": "Hub Admin",
                                                "password": S["CODER_ADMIN_PASSWORD"], "trial": False})
    print("Coder: first user 'admin' created" if st == 201 else f"Coder: first-user create FAILED (HTTP {st})")
    if st != 201: sys.exit(1)

def token():
    t = S.get("CODER_SESSION_TOKEN", "")
    if t and req("GET", "/api/v2/users/me", tok=t)[0] == 200: print("Coder: portal service token valid"); return t
    st, r = req("POST", "/api/v2/users/login", {"email": S["CODER_ADMIN_EMAIL"], "password": S["CODER_ADMIN_PASSWORD"]})
    if st != 201: print(f"Coder: admin login FAILED (HTTP {st})"); sys.exit(1)
    st, k = req("POST", "/api/v2/users/me/keys/tokens", {"lifetime": 8760 * 3600 * 10**9, "scope": "all",
                "token_name": f"devhub-portal-{int(time.time())}"}, tok=r["session_token"])
    if st != 201: print(f"Coder: token mint FAILED (HTTP {st})"); sys.exit(1)
    set_secret("CODER_SESSION_TOKEN", k["key"]); print("Coder: portal service token minted -> secrets/devhub.env")
    return k["key"]

def cli(tok, *args):
    return subprocess.run(["docker", "exec", "-e", "CODER_URL=http://127.0.0.1:3000", "-e", f"CODER_SESSION_TOKEN={tok}",
                           CONTAINER, "coder", *args], capture_output=True, text=True)

def push(tok, names):
    for n in names:
        img = IMAGES.get(n)
        template_dir = n
        overlay = None
        if n == PILOT_TEMPLATE:
            template_dir = "ubuntu-server"
            overlay, img, pinned_id = pilot_source()
            inspected = subprocess.run(
                ["docker", "image", "inspect", "--format", "{{.Id}}", img], capture_output=True, text=True,
            )
            if inspected.returncode or inspected.stdout.strip() != pinned_id:
                print("   ubuntu-server-pilot: local image must match the pinned catalog ID", file=sys.stderr)
                raise SystemExit(1)
        if img and subprocess.run(["docker", "image", "inspect", img], capture_output=True).returncode != 0:
            print(f"   {n}: image {img} not built - skipped"); continue
        staging = subprocess.run(
            ["docker", "exec", CONTAINER, "mktemp", "-d", "/tmp/devhub-template.XXXXXXXX"],
            check=True, capture_output=True, text=True,
        ).stdout.strip()
        if not staging.startswith("/tmp/devhub-template.") or not staging.removeprefix("/tmp/devhub-template.").isalnum():
            raise RuntimeError("Unexpected Coder template staging path")
        source = f"{staging}/source"
        try:
            subprocess.run(
                ["docker", "cp", os.path.join(ROOT, "templates", template_dir), f"{CONTAINER}:{source}"],
                check=True, capture_output=True,
            )
            if overlay:
                subprocess.run(
                    ["docker", "cp", overlay, f"{CONTAINER}:{source}/pilot.auto.tfvars.json"],
                    check=True, capture_output=True,
                )
            r = cli(tok, "templates", "push", n, "-d", source, "--yes", *template_variables(n))
        finally:
            subprocess.run(["docker", "exec", "--user", "0", CONTAINER, "rm", "-rf", staging], capture_output=True)
        print(f"   {n}: pushed" if r.returncode == 0 else f"   {n}: push FAILED: {(r.stderr or r.stdout).strip()[-400:]}")
        if r.returncode != 0:
            raise SystemExit(r.returncode)

def create(tok, spec):
    who, tpl = spec.split(":"); r = cli(tok, "list", "--all", "-o", "json")
    have = {f"{w['owner_name']}/{w['name']}" for w in json.loads(r.stdout or "[]")} if r.returncode == 0 else set()
    if who in have: print(f"   workspace {who}: exists"); return
    r = cli(tok, "create", who, "--template", tpl, "--yes", "--use-parameter-defaults")
    if r.returncode != 0 and "use-parameter-defaults" in (r.stderr or ""):
        r = cli(tok, "create", who, "--template", tpl, "--yes")
    print(f"   workspace {who}: created" if r.returncode == 0 else f"   workspace {who}: FAILED: {(r.stderr or r.stdout).strip()[-400:]}")

if __name__ == "__main__":
    a = sys.argv[1:]
    while "--variable" in a:
        i = a.index("--variable"); VARIABLES.append(a[i + 1]); del a[i:i + 2]
    first_user(); tok = token()
    if "--push" in a:
        i = a.index("--push"); names = []
        for x in a[i + 1:]:
            if x.startswith("--"): break
            names.append(x)
        push(tok, names)
    if "--create" in a: create(tok, a[a.index("--create") + 1])
