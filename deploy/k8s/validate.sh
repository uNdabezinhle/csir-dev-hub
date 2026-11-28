#!/usr/bin/env bash
# Offline validation of the scale-out artifacts: kubeconform (k8s + CloudNativePG CRD schemas) and a Helm render of
# the Coder chart with coder-values.yaml. Needs kubeconform + helm on PATH (CI installs them).
set -euo pipefail
cd "$(dirname "$0")"
CRDS='https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json'
kubeconform -strict -summary -schema-location default -schema-location "$CRDS" \
  namespace.yaml cnpg-cluster.yaml keycloak.yaml ingress.yaml minio.yaml secrets.example.yaml
helm repo add coder-v2 https://helm.coder.com/v2 >/dev/null 2>&1 || true
helm repo update coder-v2 >/dev/null
ver=$(sed -n 's/.*--version \([0-9.]*\).*/\1/p' coder-values.yaml | head -1)
helm template coder coder-v2/coder -n csir-devhub --version "$ver" -f coder-values.yaml > /tmp/coder-rendered.yaml
kubeconform -strict -summary /tmp/coder-rendered.yaml
echo "scale-out artifacts valid (coder chart $ver)"
