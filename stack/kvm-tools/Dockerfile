# Client tools for enrolling/testing a remote KVM host over qemu+ssh (scripts/kvm-enrol-host.sh): virsh + OpenSSH client.
FROM debian:bookworm-slim
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends libvirt-clients openssh-client ca-certificates \
    && rm -rf /var/lib/apt/lists/*
LABEL org.csir.devhub.image="kvm-tools"
