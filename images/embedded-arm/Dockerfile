# CSIR Dev Hub - embedded / ARM cross-development workspace (on the Ubuntu Server image)
# Bare-metal Cortex-M (arm-none-eabi), Linux aarch64/armhf cross compilers, CMake/Ninja, OpenOCD, gdb-multiarch and
# QEMU (user-mode: run cross-built binaries with qemu-aarch64-static; system: qemu-system-arm for board models).
# USB debug probes are NOT passed through to workspaces (use a probe on a lab machine + remote GDB/OpenOCD).
ARG BASE=csir-devhub/ubuntu-server:24.04
FROM ${BASE}
USER root
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      gcc-arm-none-eabi libnewlib-arm-none-eabi binutils-arm-none-eabi \
      gcc-aarch64-linux-gnu g++-aarch64-linux-gnu gcc-arm-linux-gnueabihf g++-arm-linux-gnueabihf \
      cmake ninja-build make gdb-multiarch openocd qemu-user-static qemu-system-arm device-tree-compiler picocom \
    && rm -rf /var/lib/apt/lists/*
LABEL org.csir.devhub.image="embedded-arm"
USER coder
WORKDIR /home/coder
