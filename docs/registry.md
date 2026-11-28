# Internal OCI registry with scan-on-push (roadmap item 6)

`docker-compose.registry.yml` (`REGISTRY_ENABLED=true`) runs `registry:2` on **127.0.0.1:5000** (internal only; behind the
proxy it is `https://registry.<domain>`). It has htpasswd auth (`secrets/registry.htpasswd`, user `REGISTRY_USER`, password
`REGISTRY_PASSWORD` in `secrets/devhub.env`, created by `scripts/bootstrap-registry.sh`), deletes enabled, and storage in the
`registry-data` volume.

## Scan-on-push flow

1. `docker push localhost:5000/<repo>:<tag>`
2. The registry sends a notification (`stack/registry/config.yml.tmpl`) to `http://portal:8088/api/hooks/registry` with the
   bearer token `REGISTRY_NOTIFY_TOKEN`. The `/api/hooks` sub-app is token-authenticated and exempt from browser CSRF.
3. The portal records the push and asks the engine broker (`/scan-registry`) to run Trivy against the registry
   reference (remote mode, registry credentials passed by env). Results go to the same scan table as local images.
4. The publish gate in policy.json (`scan_on_push`, `max_critical`, image-publisher approval) decides whether the image
   can be used in templates. Admin -> Images shows registry scans next to local ones.

## Verify

`scripts/test-roadmap.py` RG1 (401 anonymous / 200 with credentials) and RG2 (push -> Trivy scan `done`). Result on the PoC box
(2026-11-28): both pass.
