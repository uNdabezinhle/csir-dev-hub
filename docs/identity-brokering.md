# AD / Entra ID brokering (roadmap item 3)

The demo realm federates the local OpenLDAP (`csir.local`). For CSIR, `scripts/enable-idp.py` adds both real-identity options
next to it. They are **installed disabled**, so the demo LDAP keeps working until an admin switches one on.

| | AD (on-prem) | Entra ID (cloud) |
|---|---|---|
| Keycloak object | LDAP user federation `csir-ad` (vendor AD, read-only, `sAMAccountName`, StartTLS/LDAPS) | OIDC identity provider `entra-id` (`login.microsoftonline.com/<tenant>/v2.0`) |
| Groups -> roles | `group-ldap-mapper` imports AD groups under `/csir-ad`. Each mapped group carries its realm role | one Claim-to-Role mapper per role: `groups` claim contains the Entra group object ID -> realm role (sync FORCE) |
| MFA | the existing conditional TOTP flow applies, because brokered users get the same realm roles | post-broker flow `devhub-post-broker-otp` keeps the Dev Hub TOTP (`require_local_otp`), or rely on Entra Conditional Access MFA and set it to false |
| Secrets (`secrets/devhub.env`) | `AD_URL`, `AD_BIND_DN`, `AD_BIND_PASSWORD` (+ optional `AD_USERS_DN`, `AD_GROUPS_DN`) | `ENTRA_TENANT_ID`, `ENTRA_CLIENT_ID`, `ENTRA_CLIENT_SECRET` |

The mapping is in `identity/brokering/group-role-map.json`:

| Role | AD group | Entra group |
|---|---|---|
| hub-admin | CSIR-DevHub-Admins | object ID (fill in) |
| project-owner | CSIR-DevHub-ProjectOwners | |
| developer | CSIR-DevHub-Developers | |
| researcher | CSIR-DevHub-Researchers | |
| image-publisher | CSIR-DevHub-ImagePublishers | |
| auditor | CSIR-DevHub-Auditors | |

Edit the group names and object IDs to match CSIR's directory, then run:

```bash
python3 scripts/enable-idp.py --install        # idempotent; re-run after editing the map
python3 scripts/enable-idp.py --enable ad      # test bind + full sync; fails cleanly if secrets are missing
python3 scripts/enable-idp.py --enable entra   # adds the "Sign in with CSIR (Entra ID)" button
python3 scripts/enable-idp.py --status | --disable ad|entra
```

Entra app registration: redirect URI `https://sso.<domain>/realms/csir/broker/entra-id/endpoint`, a client secret, and the token
configuration claim `groups` (security groups, emitted as object IDs).

The portal and Coder need no change. They read the `groups`/realm roles from Keycloak tokens, as they do for LDAP users.

## Status

Installed on the PoC box (2026-11-28) and verified **disabled**, with demo LDAP still enabled and the MFA/SSO suites still passing (`test-roadmap.py` ID1).
Enabling fails cleanly without secrets. **Blocked for an end-to-end test:** it needs a CSIR AD bind account plus an LDAPS URL reachable from the
host, or an Entra app registration (tenant ID, client ID, secret) and test users in the mapped groups.
