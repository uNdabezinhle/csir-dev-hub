#!/usr/bin/env bash
# PoC box only: (re)install and start a local Docker Engine after the box is replaced.
# The box's original Docker sidecar (tcp://127.0.0.1:2375) can disappear on a box refresh; this script installs
# docker.io from Debian, keeps its data under /workspace/docker-data (survives box refreshes), uses iptables-legacy
# (the box firewall lives in the legacy tables with FORWARD policy DROP), and makes / rshared (node-exporter/cAdvisor).
# Idempotent. Not needed on a normal Linux server or Docker Desktop.
set -euo pipefail
if ! command -v dockerd >/dev/null; then
  sudo apt-get update -qq && sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq docker.io docker-compose docker-buildx iptables >/dev/null
fi
sudo mkdir -p /etc/docker /workspace/docker-data
[ -f /etc/docker/daemon.json ] || echo '{"data-root":"/workspace/docker-data","log-driver":"json-file","log-opts":{"max-size":"10m","max-file":"3"}}' | sudo tee /etc/docker/daemon.json >/dev/null
sudo update-alternatives --set iptables /usr/sbin/iptables-legacy >/dev/null
sudo update-alternatives --set ip6tables /usr/sbin/ip6tables-legacy >/dev/null
sudo mount --make-rshared /
[ -L /var/lib/docker ] || { sudo rmdir /var/lib/docker 2>/dev/null || true; sudo ln -s /workspace/docker-data /var/lib/docker; }   # cAdvisor reads /var/lib/docker
if ! sudo docker info >/dev/null 2>&1; then
  (sudo nohup dockerd >/tmp/dockerd.log 2>&1 &)
  for _ in $(seq 1 30); do sudo docker info >/dev/null 2>&1 && break; sleep 1; done
fi
sudo chmod 666 /var/run/docker.sock   # single-user PoC box; .env DOCKER_GID must match `getent group docker`
echo "docker $(docker version -f '{{.Server.Version}}') ready at unix:///var/run/docker.sock (gid $(getent group docker | cut -d: -f3))"
