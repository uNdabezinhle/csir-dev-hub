# Scale-out: Kubernetes (k3s) + Helm Coder + CloudNativePG (roadmap item 10)

The single-host Compose stack is right for the PoC and a pilot of about 30 to 70 users (see [sizing.md](sizing.md)). Beyond that, or when
the control plane must survive a node failure, move to Kubernetes. The artifacts are in [`deploy/k8s/`](../deploy/k8s):

| File | What |
|---|---|
| `namespace.yaml` | `csir-devhub` (control plane) and `csir-workspaces` (workspace pods, with a ResourceQuota) |
| `cnpg-cluster.yaml` | CloudNativePG `Cluster` devhub-pg: Postgres 17, 3 instances, 1 synchronous replica, WAL and base backups (gzip + AES256) to S3/MinIO, 30-day retention, nightly `ScheduledBackup`, `keycloak` role and `Database` |
| `coder-values.yaml` | Values for the official `coder-v2/coder` Helm chart (pinned to 2.38.10, the same release as the Compose stack): 2 replicas, DB URI from the CNPG app secret, Keycloak OIDC, password auth off, wildcard ingress with TLS from cert-manager, Prometheus on :2112 |
| `keycloak.yaml` | Keycloak 26.4, 2 replicas, Infinispan clustering over the kubernetes (DNS_PING) stack, on the CNPG keycloak database |
| `ingress.yaml` | TLS ingress for `sso.<domain>` (ingress-nginx + cert-manager ClusterIssuer `csir-ca`) |
| `minio.yaml` | Single-node MinIO (pilot) as the CNPG backup target. For production, use the MinIO Operator or CSIR S3 |
| `secrets.example.yaml` | Shape of the secrets to create out of band. It is not part of the kustomization |
| `validate.sh` | Offline validation: kubeconform (k8s + CNPG CRD schemas) and `helm template` of the Coder chart |

## Install order

```bash
# k3s (or RKE2/AKS/...); then cluster add-ons
helm install cnpg cnpg/cloudnative-pg -n cnpg-system --create-namespace
helm install ingress-nginx ingress-nginx/ingress-nginx -n ingress-nginx --create-namespace
helm install cert-manager jetstack/cert-manager -n cert-manager --create-namespace --set crds.enabled=true
# secrets (sealed-secrets / external-secrets / kubectl create secret ...), shaped like secrets.example.yaml
kubectl apply -k deploy/k8s
helm upgrade --install coder coder-v2/coder -n csir-devhub --version 2.38.10 -f deploy/k8s/coder-values.yaml
python3 scripts/bootstrap-identity.py      # with KEYCLOAK_URL=https://sso.<domain>: realm, LDAP/AD, TOTP, clients
python3 scripts/bootstrap-coder.py         # templates (switch them to the kubernetes provider, see below)
```

## What changes compared with Compose

- **Workspaces:** templates use the Terraform `kubernetes` provider (pods + PVCs in `csir-workspaces`) instead of the
  `docker` provider. The images in `images/` are reused unchanged and pushed to the internal registry. The network profiles become
  NetworkPolicies: dev = egress allowed, isolated = deny all except Coder.
- **VM/Windows workspaces** stay on KVM hosts over qemu+ssh ([kvm-remote.md](kvm-remote.md)), or move to KubeVirt.
- **Portal:** runs as one Deployment. It keeps its SQLite on a PVC, so it is single-replica. Its role is control-plane glue, so that is
  acceptable. Moving it to the CNPG cluster is a small change in `app/db.py`.
- **Backups:** CNPG does point-in-time recovery from WAL in S3, which replaces `pg_dump` in `backup.sh`. Coder state is all in Postgres.
  Keycloak realm export and the portal DB are still covered by `backup.sh` or a CronJob. Off-site copy: MinIO site replication or `mc mirror`.
- **Observability:** kube-prometheus-stack plus the same dashboards (`stack/grafana/dashboards`) and rules
  (`stack/prometheus/alerts.yml`). Loki and Alloy are installed with their Helm charts.

## Status

**Built but untested.** The artifacts are documented and pass validation (`deploy/k8s/validate.sh`: 17 manifests + 6 rendered
Coder chart resources valid; this also runs in CI). They have not been deployed: there is no Kubernetes cluster on the PoC box, and k3s
would not fit in its memory next to the full stack. To test it: a 3-node k3s cluster (each about 8 vCPU / 32 GB) or a CSIR-provided cluster, a
DNS zone and a CA/ACME issuer.

What *was* verified on the box is the S3 side of the design. The in-stack MinIO (`docker-compose.minio.yml`) receives
every backup set off-site (see [backup.md](backup.md#off-site-copies-s3--minio)), and a restore from the S3 copy passed
`restore.sh --verify`.
