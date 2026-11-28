#!/usr/bin/env bash
# Smoke test of the TLS reverse proxy: every hostname answers over HTTPS with a certificate that chains to the
# exported internal CA (curl --resolve, no DNS / hosts-file changes needed). Usage: scripts/test-proxy.sh
set -uo pipefail
cd "$(dirname "$0")/.."
envget(){ grep -E "^$1=" .env 2>/dev/null | tail -1 | cut -d= -f2-; }
D=$(envget DEVHUB_DOMAIN); D=${D:-devhub.local}; PORT=$(envget PROXY_HTTPS_PORT); PORT=${PORT:-443}; IP=127.0.0.1
./scripts/proxy-ca.sh >/dev/null || { echo "FAIL proxy container / CA not available"; exit 1; }
pass=0; fail=0
chk(){ # name url expect-regex(status) [body-regex]
  local out code body; out=$(curl -s -m 15 --cacert certs/devhub-local-root.crt --resolve "$2:$PORT:$IP" -o /tmp/proxy-body -w '%{http_code} %{ssl_verify_result}' "https://$2:$PORT$3")
  code=${out% *}; body=$(head -c 4000 /tmp/proxy-body)
  if [[ $code =~ $4 ]] && [[ ${out#* } == 0 ]] && { [ -z "${5:-}" ] || grep -qiE "$5" <<<"$body"; }; then echo "PASS $1 https://$2$3 -> $code (TLS verified)"; pass=$((pass+1))
  else echo "FAIL $1 https://$2$3 -> $out"; fail=$((fail+1)); fi; }
chk "P1 portal"   "portal.$D"  /login            '^200$' 'CSIR'
chk "P2 coder"    "coder.$D"   /healthz          '^200$' 'OK'
chk "P3 keycloak" "sso.$D"     /realms/csir      '^200$' '"realm":"csir"'
chk "P4 grafana"  "grafana.$D" /api/health       '^200$' 'database'
chk "P5 guac"     "guac.$D"    /guacamole/       '^200$' 'guac'
# HTTP -> HTTPS redirect, HSTS header, cert subject covers the hostname
loc=$(curl -s -m 10 -o /dev/null -w '%{redirect_url}' --resolve "portal.$D:${PROXY_HTTP_PORT:-80}:$IP" "http://portal.$D:${PROXY_HTTP_PORT:-80}/")
[[ $loc == https://portal.$D* ]] && { echo "PASS P6 http->https redirect ($loc)"; pass=$((pass+1)); } || { echo "FAIL P6 redirect [$loc]"; fail=$((fail+1)); }
h=$(curl -sI -m 10 --cacert certs/devhub-local-root.crt --resolve "portal.$D:$PORT:$IP" "https://portal.$D:$PORT/login" | tr -d '\r' | grep -i '^strict-transport-security')
[ -n "$h" ] && { echo "PASS P7 HSTS header present"; pass=$((pass+1)); } || { echo "FAIL P7 HSTS"; fail=$((fail+1)); }
san=$(echo | openssl s_client -connect $IP:$PORT -servername "coder.$D" 2>/dev/null | openssl x509 -noout -ext subjectAltName 2>/dev/null | tr -d ' \n')
[[ $san == *"DNS:coder.$D"* ]] && { echo "PASS P8 certificate SAN = coder.$D (issuer: internal CA)"; pass=$((pass+1)); } || { echo "FAIL P8 SAN [$san]"; fail=$((fail+1)); }
echo "$pass passed, $fail failed"; [ $fail = 0 ]
