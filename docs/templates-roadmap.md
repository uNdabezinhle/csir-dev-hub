# Additional workspace templates (roadmap item 9)

All four are generated from existing templates by `scripts/gen-templates.py`, so fixes to the base templates carry over. CI runs
`--check` to catch drift. Images are built by `scripts/build-images.sh`.

| Template | Image | What | Status |
|---|---|---|---|
| `jupyter` | `images/jupyter` (ubuntu-server + JupyterLab, numpy/pandas/scikit-learn/matplotlib) | JupyterLab as a Coder app (path proxy, `allow_remote_access`). The **Open JupyterLab** button is on the portal home. Parameter `gpu` (none/all) adds `--gpus` (NVIDIA Container Toolkit on the host) | verified CPU-only (app healthy, kernel imports sklearn). GPU **untested**: no GPU on the box. Unblock: a host with an NVIDIA GPU + nvidia-container-toolkit |
| `dotnet-java` | `images/dotnet-java` (.NET 8 SDK, Temurin 21 JDK, Maven, Gradle) | Enterprise app development | verified (`dotnet new console` + run, `javac` + run) |
| `embedded-arm` | `images/embedded-arm` (gcc-arm-none-eabi, aarch64 cross-gcc, qemu-user/system-arm, OpenOCD, gdb-multiarch) | Embedded / ARM development | verified (aarch64 binary runs under qemu-aarch64, Cortex-M4 ELF links) |
| `windows11-kvm` | Windows 11 golden qcow2 on a KVM host | UEFI + vTPM + Secure Boot, licence seat, RDP via Guacamole | pushed but catalog-gated. **Blocked** without a KVM host + Win11 image ([kvm-remote.md](kvm-remote.md)) |
