#!/usr/bin/env bash
# Enrol a real KVM host for VM/Windows workspaces over qemu+ssh (no libvirt TCP on the network).
#   scripts/kvm-enrol-host.sh <user>@<kvm-host> [--port 22] [--prepare] [--push] [--yes]
#   scripts/kvm-enrol-host.sh --status | --disable
# Steps:
#   1. key: secrets/kvm/id_ed25519 (generated once, chmod 600). Install secrets/kvm/id_ed25519.pub in
#      ~<user>/.ssh/authorized_keys on the host (the user must be in the 'libvirt' group). Restrict it there with
#      from="<devhub-host-ip>",no-port-forwarding,no-X11-forwarding,no-agent-forwarding,no-pty.
#   2. host key: ssh-keyscan -> secrets/kvm/known_hosts; the SHA256 fingerprint is printed - compare it with
#      `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` ON THE HOST before answering yes (or pass --yes).
#   3. test: virsh -c qemu+ssh://... version / capabilities (KVM present?) / pools / networks
#   4. --prepare: define the 'default' + 'golden' dir pools and the csir-dev / csir-isolated / csir-windows-licensed
#      networks (stack/libvirt/networks) on the host when missing
#   5. writes KVM_REMOTE_ENABLED=true + KVM_HOST_URI to .env -> docker-compose.kvm-remote.yml mounts the key into
#      Coder; the portal publishes the KVM-gated catalog items (windows11-kvm) once the URI is set
#   6. --push: pushes ubuntu-vm / windows-kvm / windows11-kvm with libvirt_uri pointing at the host (domain_type kvm)
# Cannot be exercised without a real KVM host; scripts/test-kvm-remote.sh proves the transport against the PoC
# libvirt container with a temporary sshd.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -n "${DOCKER_HOST:-}" ] || { [ -S /var/run/docker.sock ] && export DOCKER_HOST=unix:///var/run/docker.sock || export DOCKER_HOST=tcp://127.0.0.1:2375; }
KDIR=secrets/kvm; IMG=csir-devhub/kvm-tools:local; CKEY=/home/coder/.ssh/kvm   # key path inside the Coder container
setenv(){ grep -q "^$1=" .env && sed -i "s|^$1=.*|$1=$2|" .env || echo "$1=$2" >> .env; }
case "${1:-}" in
  --status) grep -E '^(KVM_REMOTE_ENABLED|KVM_HOST_URI)=' .env || echo "no remote KVM host enrolled"; exit 0 ;;
  --disable) setenv KVM_REMOTE_ENABLED false; setenv KVM_HOST_URI ""; echo "remote KVM disabled (./scripts/dc.sh up -d portal coder)"; exit 0 ;;
  ""|-h|--help) sed -n '2,19p' "$0"; exit 2 ;;
esac
TARGET=$1; shift; PORT=22; PREPARE=0; PUSH=0; YES=0
while [ $# -gt 0 ]; do case $1 in --port) PORT=$2; shift;; --prepare) PREPARE=1;; --push) PUSH=1;; --yes) YES=1;; *) echo "unknown option $1"; exit 2;; esac; shift; done
[[ $TARGET == *@* ]] || { echo "target must be user@host"; exit 2; }
USER_=${TARGET%@*}; HOST=${TARGET#*@}
umask 077; mkdir -p "$KDIR"; chmod 700 "$KDIR"
docker image inspect "$IMG" >/dev/null 2>&1 || docker build -q -t "$IMG" stack/kvm-tools >/dev/null
[ -f "$KDIR/id_ed25519" ] || { ssh-keygen -q -t ed25519 -N "" -C "csir-devhub-provisioner" -f "$KDIR/id_ed25519"; echo "generated $KDIR/id_ed25519"; }
[ "$(id -u)" = 1000 ] || echo "NOTE: Coder runs as uid 1000 - make the key readable for it: sudo chown -R 1000:1000 $KDIR"
echo "public key (authorized_keys on $HOST for $USER_):"; cat "$KDIR/id_ed25519.pub"
# host key pinning (run inside the core network so container hostnames such as 'libvirt' resolve too)
NET=(); docker network inspect csir-devhub-core >/dev/null 2>&1 && NET=(--network csir-devhub-core)
SCAN=$(docker run --rm "${NET[@]}" --entrypoint ssh-keyscan "$IMG" -p "$PORT" -t ed25519 "$HOST" 2>/dev/null || true)
[ -n "$SCAN" ] || SCAN=$(ssh-keyscan -p "$PORT" -t ed25519 "$HOST" 2>/dev/null || true)
[ -n "$SCAN" ] || { echo "ssh-keyscan $HOST:$PORT failed (host down / firewall?)"; exit 1; }
echo "host key: $(printf '%s\n' "$SCAN" | ssh-keygen -lf - | awk '{print $2}')"
if [ $YES = 0 ]; then read -r -p "Does this fingerprint match the host's /etc/ssh/ssh_host_ed25519_key.pub? [y/N] " a; [ "$a" = y ] || exit 1; fi
printf '%s\n' "$SCAN" > "$KDIR/known_hosts"; chmod 600 "$KDIR/known_hosts"
URI="qemu+ssh://$USER_@$HOST:$PORT/system"
virsh(){ docker run --rm -i "${NET[@]}" -v "$PWD/$KDIR:/kvm-src:ro" --entrypoint sh "$IMG" -c \
  'mkdir -p /root/.ssh && cp /kvm-src/id_ed25519 /root/.ssh/id_ed25519 && cp /kvm-src/known_hosts /root/.ssh/known_hosts && chmod 600 /root/.ssh/* && exec virsh -c "$0" "$@"' "$URI" "$@"; }
echo "== virsh over qemu+ssh"
virsh version | sed 's/^/   /'
caps=$(virsh capabilities); grep -q "<domain type='kvm'" <<<"$caps" && echo "   KVM acceleration: available" || echo "   WARN: no KVM domain type (TCG only - Windows will be impractically slow)"
virsh nodeinfo | grep -E 'CPU\(s\)|Memory size' | sed 's/^/   /'
if [ $PREPARE = 1 ]; then
  for p in "default /var/lib/libvirt/images" "golden /var/lib/libvirt/images/golden"; do set -- $p
    virsh pool-info "$1" >/dev/null 2>&1 || { virsh pool-define-as "$1" dir --target "$2" && virsh pool-build "$1" && virsh pool-autostart "$1"; }
    virsh pool-start "$1" >/dev/null 2>&1 || true; done
  for f in stack/libvirt/networks/*.xml; do n=$(basename "$f" .xml)
    virsh net-info "$n" >/dev/null 2>&1 || { virsh net-define /dev/stdin < "$f" && virsh net-autostart "$n"; }
    virsh net-start "$n" >/dev/null 2>&1 || true; done
fi
echo "== pools / networks"; virsh pool-list --all | sed 's/^/   /'; virsh net-list --all | sed 's/^/   /'
missing=""; for n in default golden; do virsh pool-info $n >/dev/null 2>&1 || missing+=" pool:$n"; done
for n in csir-dev csir-isolated csir-windows-licensed; do virsh net-info $n >/dev/null 2>&1 || missing+=" net:$n"; done
[ -z "$missing" ] || { echo "missing on host:$missing (re-run with --prepare)"; exit 1; }
setenv KVM_REMOTE_ENABLED true; setenv KVM_HOST_URI "$URI"
echo "enrolled: KVM_HOST_URI=$URI (.env). Next: ./scripts/dc.sh up -d coder portal"
if [ $PUSH = 1 ]; then
  ./scripts/dc.sh up -d coder portal
  CURI="$URI?keyfile=$CKEY/id_ed25519&knownhosts=$CKEY/known_hosts"
  python3 scripts/bootstrap-coder.py --push ubuntu-vm windows-kvm windows11-kvm --variable "libvirt_uri=$CURI" --variable domain_type=kvm
fi
