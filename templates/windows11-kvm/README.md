# windows11-kvm template (Windows 11 developer desktop)
Generated from `templates/windows-kvm` by `scripts/gen-templates.py`: same libvirt design (CoW system disk on a golden
image, D: data disk, cloudbase-init Coder agent, q35 + OVMF Secure Boot + swtpm TPM 2.0, RDP via Guacamole only) with
Windows 11 sizing (4 vCPU / 8 GB default, 60 GB D:) and golden image `win11-ent-golden.qcow2`.
- **Remote KVM host only**: `libvirt_uri` has no default; `scripts/bootstrap-coder.py --push windows11-kvm` fills it
  from `KVM_HOST_URI` (+ provisioner key / pinned host key) once `scripts/kvm-enrol-host.sh` has enrolled a host.
- Portal: catalog item `requires: kvm-host` - unpublishable until a host is enrolled; non-admins need an approved
  request (policy.json `approvals.require_approval_templates`); consumes a `windows-kms` seat.
- **Not buildable on the PoC box** (no real KVM, no Windows 11 golden image). The qemu+ssh transport itself is
  verified by `scripts/test-kvm-remote.sh` (enrol, virsh, Coder plan over SSH, wrong host key refused).
