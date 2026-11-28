#!/usr/bin/env bash
# Proves the remote-KVM path (qemu+ssh) end to end WITHOUT a real KVM host: a temporary sshd container on the core
# network stands in for the host (its libvirt socket is relayed to the PoC libvirt container), then:
#   K1 kvm-enrol-host.sh pins the host key, authenticates with the provisioner key and runs virsh over qemu+ssh
#   K2 .env gets KVM_REMOTE_ENABLED/KVM_HOST_URI and the portal publishes the kvm-host-gated windows11-kvm item
#   K3 Coder (terraform-provider-libvirt native SSH, key mounted by docker-compose.kvm-remote.yml) plans windows11-kvm
#      against the remote URI during `templates push`
#   K4 a wrong host key is refused (provider verifies against the pinned known_hosts)
# Afterwards everything is reverted (sshd removed, enrolment disabled, windows11-kvm re-pushed and unpublished).
# Refuses to run when a real host is already enrolled. Recreates the coder + portal containers twice (brief agent
# reconnects; running workspaces are not touched).
set -uo pipefail
cd "$(dirname "$0")/.."
[ -n "${DOCKER_HOST:-}" ] || { [ -S /var/run/docker.sock ] && export DOCKER_HOST=unix:///var/run/docker.sock || export DOCKER_HOST=tcp://127.0.0.1:2375; }
grep -q '^KVM_REMOTE_ENABLED=true' .env && { echo "a remote KVM host is enrolled - not running the simulation"; exit 2; }
pass=0; fail=0; ok(){ echo "PASS $*"; pass=$((pass+1)); }; ko(){ echo "FAIL $*"; fail=$((fail+1)); }
C=csir-devhub-kvm-sshtest
cleanup(){
  docker rm -f $C >/dev/null 2>&1
  ./scripts/kvm-enrol-host.sh --disable >/dev/null
  ./scripts/dc.sh up -d coder portal >/dev/null 2>&1
  sleep 10; python3 scripts/bootstrap-coder.py --push windows11-kvm >/dev/null 2>&1 || echo "WARN: windows11-kvm re-push failed"
}
trap cleanup EXIT
mkdir -p secrets/kvm; chmod 700 secrets/kvm
[ -f secrets/kvm/id_ed25519 ] || ssh-keygen -q -t ed25519 -N "" -C csir-devhub-provisioner -f secrets/kvm/id_ed25519
docker rm -f $C >/dev/null 2>&1
docker run -d --name $C --network csir-devhub-core --network-alias kvm-sshtest -v "$PWD/secrets/kvm/id_ed25519.pub:/tmp/key.pub:ro" \
  --entrypoint bash csir-devhub/libvirt:local -c '
    apt-get update -qq >/dev/null && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openssh-server socat >/dev/null
    mkdir -p /run/sshd /root/.ssh /run/libvirt && cp /tmp/key.pub /root/.ssh/authorized_keys && chmod 600 /root/.ssh/authorized_keys
    rm -f /run/libvirt/libvirt-sock
    socat UNIX-LISTEN:/run/libvirt/libvirt-sock,fork,mode=600 TCP:libvirt:16509 &
    exec /usr/sbin/sshd -D -e -p 2222 -o PasswordAuthentication=no -o PermitRootLogin=prohibit-password' >/dev/null
for _ in $(seq 1 60); do docker exec $C sh -c 'pgrep -x sshd >/dev/null && [ -S /run/libvirt/libvirt-sock ]' 2>/dev/null && break; sleep 2; done
out=$(./scripts/kvm-enrol-host.sh root@kvm-sshtest --port 2222 --yes 2>&1)
grep -q "enrolled: KVM_HOST_URI=qemu+ssh://root@kvm-sshtest:2222/system" <<<"$out" && grep -q "Running hypervisor" <<<"$out" \
  && ok "K1 enrol: host key pinned, key auth, virsh over qemu+ssh ($(grep -m1 'Running hypervisor' <<<"$out" | xargs))" || { ko "K1 enrol"; echo "$out" | tail -8; }
./scripts/dc.sh up -d coder portal >/dev/null 2>&1; sleep 20
pub=$(docker exec csir-devhub-portal-1 python -c "from app import db; print(db.one(\"SELECT published FROM catalog WHERE template='windows11-kvm'\")['published'])" 2>/dev/null)
# the gate only re-publishes what it hid; on a fresh DB the seed is unpublished -> check the publish CHECK instead
chk=$(docker exec csir-devhub-portal-1 python -c "from app import roadmap; print(roadmap.kvm_publish_check('windows11-kvm')[0])" 2>/dev/null)
[ "$chk" = True ] && ok "K2 portal: windows11-kvm publishable with an enrolled host (published=$pub)" || ko "K2 portal publish check ($chk)"
r=$(python3 scripts/bootstrap-coder.py --push windows11-kvm 2>&1 | tail -1)
[[ $r == *"windows11-kvm: pushed"* ]] && ok "K3 Coder planned windows11-kvm over qemu+ssh (native SSH, pinned host key)" || { ko "K3 coder push"; echo "$r"; }
cp secrets/kvm/known_hosts /tmp/kh.bak; awk '{print $1, $2, "AAAAC3NzaC1lZDI1NTE5AAAAIBadKeyBadKeyBadKeyBadKeyBadKeyBadKeyBadKey00"}' /tmp/kh.bak > secrets/kvm/known_hosts
r=$(python3 scripts/bootstrap-coder.py --push windows11-kvm 2>&1); cp /tmp/kh.bak secrets/kvm/known_hosts; chmod 600 secrets/kvm/known_hosts; rm -f /tmp/kh.bak
[[ $r == *"push FAILED"* ]] && ok "K4 wrong host key refused (plan fails, nothing pushed)" || { ko "K4 wrong host key accepted"; echo "$r" | tail -3; }
echo "$pass passed, $fail failed"; [ $fail = 0 ]
