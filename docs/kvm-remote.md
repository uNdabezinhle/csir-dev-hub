# Remote KVM host readiness (roadmap item 1)

The PoC runs VMs in a libvirt container with TCG software emulation. Windows needs real KVM, so production VM workspaces
run on one or more KVM hosts reached over **qemu+ssh**. libvirt is not exposed over TCP on the network.

```bash
scripts/kvm-enrol-host.sh devhub@kvm01.csir.local --prepare --push
```

1. Generates `secrets/kvm/id_ed25519` (chmod 600). Install the `.pub` on the host restricted with
   `from="<devhub-ip>",no-port-forwarding,no-pty,...`. The user must be in the `libvirt` group.
2. Pins the host key in `secrets/kvm/known_hosts` and prints the fingerprint for out-of-band comparison.
3. Tests `virsh` (version, KVM capability, pools, networks) using the `csir-devhub/kvm-tools` image (`stack/kvm-tools`).
4. `--prepare`: defines the pools and the csir-dev / csir-isolated / csir-windows-licensed networks on the host.
5. Writes `KVM_REMOTE_ENABLED=true` and `KVM_HOST_URI` to `.env`. `docker-compose.kvm-remote.yml` mounts the key into Coder
   (provider URI `qemu+ssh://user@host/system?keyfile=...&knownhosts=...`).
6. `--push`: pushes ubuntu-vm, windows-kvm and windows11-kvm with `libvirt_uri` set to the host and `domain_type=kvm`.

## Catalog gating

`catalog.json` marks windows-kvm as `requires: ["kvm"]` and windows11-kvm as `requires: ["kvm-host"]`. Until a host is
enrolled (`KVM_HOST_URI` set), the portal keeps them unpublished and blocks manual publishing with an explanation. After enrolment it
publishes them. It only re-publishes items that it hid itself.

## Windows 11 template

`templates/windows11-kvm` (generated from windows-kvm by `scripts/gen-templates.py`) uses UEFI + vTPM 2.0 (swtpm on the host)
and Secure Boot, a golden image built with `packer/windows-2022` adapted for Win11 (or a sysprepped Win11 qcow2 in the
`golden` pool), the licence broker seat (`windows-licensed` network) and brokered RDP through Guacamole. RDP is never exposed on a host port.

## Status

- **Verified:** the transport. `scripts/test-kvm-remote.sh` K1-K4 (4/4 on 2026-11-28) runs a temporary sshd next to the PoC libvirt
  container, enrols it with the real script, has Coder's libvirt provider connect over qemu+ssh with pinned keys, and reverts.
  Catalog gating is covered by portal unit tests.
- **Blocked:** a real Windows VM on KVM. It needs a KVM-capable host (VT-x/AMD-V, about 16 GB+ RAM) reachable over SSH from the Dev Hub host,
  a Windows 11 Enterprise ISO/golden image and KMS/AD activation on the windows-licensed network.
