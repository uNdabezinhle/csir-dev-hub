#!/usr/bin/env python3
"""Keycloak identity brokering for CSIR: AD (LDAP user federation 'csir-ad') and Entra ID (OIDC IdP 'entra-id').
  scripts/enable-idp.py --install          create/refresh both, DISABLED (safe; idempotent; demo OpenLDAP untouched)
  scripts/enable-idp.py --enable ad|entra  fill connection secrets from secrets/devhub.env, enable (AD: test bind + sync)
  scripts/enable-idp.py --disable ad|entra
  scripts/enable-idp.py --status
Group -> role mapping: identity/brokering/group-role-map.json (six realm roles; the realm roles drive the portal RBAC
and the conditional TOTP flow exactly like the demo LDAP groups).
  AD    : group-ldap-mapper imports AD groups under /csir-ad; each mapped /csir-ad/<group> gets its realm role.
  Entra : one 'Claim to Role' mapper per role (groups claim == Entra group object ID -> realm role, sync FORCE);
          optional post-broker OTP flow (require_local_otp) so brokered logins keep the Dev Hub TOTP factor.
Secrets (never printed): AD_URL, AD_BIND_DN, AD_BIND_PASSWORD [AD_USERS_DN, AD_GROUPS_DN];
ENTRA_TENANT_ID, ENTRA_CLIENT_ID, ENTRA_CLIENT_SECRET."""
import json, os, sys, urllib.parse, urllib.request, urllib.error, time
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
def envfile(p):
    d = {}
    if os.path.exists(p):
        for l in open(p):
            l = l.strip()
            if l and not l.startswith("#") and "=" in l: k, v = l.split("=", 1); d[k] = v
    return d
S = envfile(f"{ROOT}/secrets/devhub.env"); E = envfile(f"{ROOT}/.env")
KC = os.environ.get("KEYCLOAK_URL") or f"http://{E.get('HOST_IP', '127.0.0.1')}:{E.get('KEYCLOAK_PORT', '8080')}"
REALM = "csir"; MAP = json.load(open(f"{ROOT}/identity/brokering/group-role-map.json"))
AD_NAME, ENTRA_ALIAS, OTP_FLOW = "csir-ad", "entra-id", "devhub-post-broker-otp"
TOKEN = None

def kc(method, path, body=None, ok404=False):
    req = urllib.request.Request(f"{KC}/admin/realms/{REALM}{path}", method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            d = r.read(); return json.loads(d) if d else None
    except urllib.error.HTTPError as e:
        if e.code == 404 and ok404: return None
        if e.code == 409: return None
        raise RuntimeError(f"{method} {path}: HTTP {e.code} {e.read()[:200]!r}")

def login():
    global TOKEN
    data = urllib.parse.urlencode({"grant_type": "password", "client_id": "admin-cli", "username": "admin", "password": S["KEYCLOAK_ADMIN_PASSWORD"]}).encode()
    TOKEN = json.load(urllib.request.urlopen(f"{KC}/realms/master/protocol/openid-connect/token", data, timeout=30))["access_token"]

def realm_role(name): return kc("GET", f"/roles/{urllib.parse.quote(name)}")

# ---------------------------------------------------------------- AD (LDAP federation)
def ad_component():
    return next((c for c in kc("GET", "/components?type=org.keycloak.storage.UserStorageProvider") or [] if c["name"] == AD_NAME), None)

def ad_config(enabled):
    a = MAP["ad"]
    return {"vendor": ["ad"], "connectionUrl": [S.get("AD_URL", "ldaps://ad.invalid:636")], "bindDn": [S.get("AD_BIND_DN", "")],
            "bindCredential": [S.get("AD_BIND_PASSWORD", "")], "usersDn": [S.get("AD_USERS_DN", a["users_dn"])],
            "customUserSearchFilter": [a["user_filter"]], "usernameLDAPAttribute": ["sAMAccountName"], "rdnLDAPAttribute": ["cn"],
            "uuidLDAPAttribute": ["objectGUID"], "userObjectClasses": ["person, organizationalPerson, user"], "editMode": ["READ_ONLY"],
            "importEnabled": ["true"], "syncRegistrations": ["false"], "searchScope": ["2"], "authType": ["simple"], "pagination": ["true"],
            "useTruststoreSpi": ["always"], "startTls": ["false"], "trustEmail": ["true"], "connectionPooling": ["true"],
            "fullSyncPeriod": ["86400"], "changedSyncPeriod": ["900"], "allowKerberosAuthentication": ["false"],
            "enabled": ["true" if enabled else "false"], "priority": ["10"], "cachePolicy": ["DEFAULT"]}

def install_ad():
    realm_id = kc("GET", "")["id"]; c = ad_component()
    if not c:
        kc("POST", "/components", {"name": AD_NAME, "providerId": "ldap", "providerType": "org.keycloak.storage.UserStorageProvider",
                                   "parentId": realm_id, "config": ad_config(False)}); c = ad_component()
    # Keycloak groups /csir-ad/<AD group> carrying the realm role (the LDAP mapper fills membership on login/sync)
    parent = next((g for g in kc("GET", "/groups?briefRepresentation=false&search=csir-ad") or [] if g["path"] == MAP["ad"]["kc_group_path"]), None)
    if not parent:
        kc("POST", "/groups", {"name": MAP["ad"]["kc_group_path"].strip("/")})
        parent = next(g for g in kc("GET", "/groups?search=csir-ad") if g["path"] == MAP["ad"]["kc_group_path"])
    mappers = kc("GET", f"/components?parent={c['id']}") or []
    if not any(m["name"] == "csir-ad-groups" for m in mappers):
        kc("POST", "/components", {"name": "csir-ad-groups", "providerId": "group-ldap-mapper",
            "providerType": "org.keycloak.storage.ldap.mappers.LDAPStorageMapper", "parentId": c["id"],
            "config": {"groups.dn": [S.get("AD_GROUPS_DN", MAP["ad"]["groups_dn"])], "group.name.ldap.attribute": ["cn"],
                       "group.object.classes": ["group"], "preserve.group.inheritance": ["false"], "membership.ldap.attribute": ["member"],
                       "membership.attribute.type": ["DN"], "membership.user.ldap.attribute": ["sAMAccountName"], "mode": ["READ_ONLY"],
                       "user.roles.retrieve.strategy": ["LOAD_GROUPS_BY_MEMBER_ATTRIBUTE_RECURSIVELY"], "groups.path": [MAP["ad"]["kc_group_path"]],
                       "groups.ldap.filter": ["(|" + "".join(f"(cn={r['ad_group']})" for r in MAP["roles"].values() if r["ad_group"]) + ")"],
                       "drop.non.existing.groups.during.sync": ["false"], "ignore.missing.groups": ["true"]}})
    children = {g["name"]: g for g in (kc("GET", f"/groups/{parent['id']}/children?max=100") or [])}
    for role, r in MAP["roles"].items():
        if not r["ad_group"]: continue
        if r["ad_group"] not in children:
            kc("POST", f"/groups/{parent['id']}/children", {"name": r["ad_group"]})
            children = {g["name"]: g for g in kc("GET", f"/groups/{parent['id']}/children?max=100")}
        kc("POST", f"/groups/{children[r['ad_group']]['id']}/role-mappings/realm", [realm_role(role)])
    return c

# ---------------------------------------------------------------- Entra ID (OIDC IdP)
def entra_idp(enabled):
    t = S.get("ENTRA_TENANT_ID", "00000000-0000-0000-0000-000000000000"); base = f"https://login.microsoftonline.com/{t}"
    cfg = {"issuer": f"{base}/v2.0", "authorizationUrl": f"{base}/oauth2/v2.0/authorize", "tokenUrl": f"{base}/oauth2/v2.0/token",
           "logoutUrl": f"{base}/oauth2/v2.0/logout", "jwksUrl": f"{base}/discovery/v2.0/keys", "userInfoUrl": "https://graph.microsoft.com/oidc/userinfo",
           "clientId": S.get("ENTRA_CLIENT_ID", "unset"), "clientSecret": S.get("ENTRA_CLIENT_SECRET", "unset"), "clientAuthMethod": "client_secret_post",
           "defaultScope": "openid profile email", "validateSignature": "true", "useJwksUrl": "true", "pkceEnabled": "true", "pkceMethod": "S256",
           "syncMode": "FORCE", "backchannelSupported": "false", "disableUserInfo": "true"}
    d = {"alias": ENTRA_ALIAS, "displayName": MAP["entra"]["display_name"], "providerId": "oidc", "enabled": enabled, "trustEmail": True,
         "storeToken": False, "firstBrokerLoginFlowAlias": "first broker login", "config": cfg}
    if MAP["entra"].get("require_local_otp"): d["postBrokerLoginFlowAlias"] = OTP_FLOW
    return d

def ensure_otp_flow():
    flows = {f["alias"]: f for f in kc("GET", "/authentication/flows")}
    if OTP_FLOW not in flows:
        kc("POST", "/authentication/flows", {"alias": OTP_FLOW, "description": "Dev Hub TOTP after an external (Entra ID) login",
                                              "providerId": "basic-flow", "topLevel": True, "builtIn": False})
        kc("POST", f"/authentication/flows/{OTP_FLOW}/executions/execution", {"provider": "auth-otp-form"})
        ex = kc("GET", f"/authentication/flows/{OTP_FLOW}/executions")[0]; ex["requirement"] = "REQUIRED"
        kc("PUT", f"/authentication/flows/{OTP_FLOW}/executions", ex)

def install_entra():
    if MAP["entra"].get("require_local_otp"): ensure_otp_flow()
    cur = kc("GET", f"/identity-provider/instances/{ENTRA_ALIAS}", ok404=True)
    if cur is None: kc("POST", "/identity-provider/instances", entra_idp(False))
    have = {m["name"] for m in kc("GET", f"/identity-provider/instances/{ENTRA_ALIAS}/mappers") or []}
    want = [("username", "oidc-username-idp-mapper", {"template": "${CLAIM.preferred_username}", "syncMode": "FORCE"})]
    want += [(f"role-{role}", "oidc-role-idp-mapper", {"claim": "groups", "claim.value": r["entra_group_id"], "role": role, "syncMode": "FORCE"})
             for role, r in MAP["roles"].items() if r["entra_group_id"]]
    for name, typ, cfg in want:
        if name not in have:
            kc("POST", f"/identity-provider/instances/{ENTRA_ALIAS}/mappers", {"name": name, "identityProviderAlias": ENTRA_ALIAS,
                                                                                "identityProviderMapper": typ, "config": cfg})
    return len(want) - 1

# ---------------------------------------------------------------- commands
def status():
    c = ad_component(); i = kc("GET", f"/identity-provider/instances/{ENTRA_ALIAS}", ok404=True)
    demo = next((x for x in kc("GET", "/components?type=org.keycloak.storage.UserStorageProvider") if x["name"] == "csir-openldap"), None)
    out = {"demo_ldap_enabled": bool(demo) and demo["config"].get("enabled", ["true"])[0] == "true",
           "ad": None if not c else {"enabled": c["config"].get("enabled", ["false"])[0] == "true", "url_set": bool(S.get("AD_URL"))},
           "entra": None if not i else {"enabled": i["enabled"], "tenant_set": bool(S.get("ENTRA_TENANT_ID")), "post_broker_flow": i.get("postBrokerLoginFlowAlias")}}
    print(json.dumps(out)); return out

def set_ad(enabled):
    c = install_ad()
    if enabled:
        miss = [k for k in ("AD_URL", "AD_BIND_DN", "AD_BIND_PASSWORD") if not S.get(k)]
        if miss: sys.exit(f"AD: missing in secrets/devhub.env: {miss}")
        t = {"action": "testAuthentication", "connectionUrl": S["AD_URL"], "bindDn": S["AD_BIND_DN"], "bindCredential": S["AD_BIND_PASSWORD"],
             "useTruststoreSpi": "always", "connectionTimeout": "10000", "authType": "simple", "componentId": c["id"]}
        kc("POST", "/testLDAPConnection", t); print("AD: bind test ok")
    c["config"] = {**c["config"], **ad_config(enabled)}; kc("PUT", f"/components/{c['id']}", c)
    if enabled: print("AD: sync", kc("POST", f"/user-storage/{c['id']}/sync?action=triggerFullSync"))
    print(f"AD federation '{AD_NAME}': {'ENABLED' if enabled else 'disabled'}")

def set_entra(enabled):
    install_entra()
    if enabled:
        miss = [k for k in ("ENTRA_TENANT_ID", "ENTRA_CLIENT_ID", "ENTRA_CLIENT_SECRET") if not S.get(k)]
        if miss: sys.exit(f"Entra: missing in secrets/devhub.env: {miss}")
        if not any(r["entra_group_id"] for r in MAP["roles"].values()): print("WARN: no entra_group_id mapped - brokered users get no Dev Hub role")
    cur = kc("GET", f"/identity-provider/instances/{ENTRA_ALIAS}"); new = entra_idp(enabled)
    cur.update({k: v for k, v in new.items() if k != "config"}); cur["config"] = {**cur.get("config", {}), **new["config"]}
    kc("PUT", f"/identity-provider/instances/{ENTRA_ALIAS}", cur)
    print(f"Entra ID IdP '{ENTRA_ALIAS}': {'ENABLED' if enabled else 'disabled'} (redirect URI: {KC}/realms/{REALM}/broker/{ENTRA_ALIAS}/endpoint)")

if __name__ == "__main__":
    a = sys.argv[1:]
    if not a: print(__doc__); sys.exit(2)
    login()
    if a[0] == "--install":
        install_ad(); n = install_entra()
        print(f"installed (disabled): LDAP federation '{AD_NAME}' + group mapper, Entra IdP '{ENTRA_ALIAS}' ({n} role mappers)"); status()
    elif a[0] in ("--enable", "--disable") and len(a) > 1 and a[1] in ("ad", "entra"):
        (set_ad if a[1] == "ad" else set_entra)(a[0] == "--enable")
    elif a[0] == "--status": status()
    else: print(__doc__); sys.exit(2)
