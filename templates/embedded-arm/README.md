# embedded-arm template
Embedded / ARM cross development (`images/embedded-arm`): arm-none-eabi GCC + newlib (Cortex-M), aarch64 and armhf Linux
cross compilers, CMake, Ninja, gdb-multiarch, OpenOCD, device-tree compiler, QEMU user-mode (`qemu-aarch64-static ./a.out`)
and `qemu-system-arm` board models. `main.tf` is **generated** from `ubuntu-server` by `scripts/gen-templates.py`.
USB debug probes are not passed into workspaces: attach the probe to a lab machine and use remote GDB/OpenOCD
(`target extended-remote lab-host:3333`) over an allowed network profile.
Verified: aarch64 static binary built and run under QEMU; Cortex-M4 ELF linked.
