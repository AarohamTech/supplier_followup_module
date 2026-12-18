#!/usr/bin/env bash
# One-time, needs sudo: Docker + NVIDIA Container Toolkit, so containers can use the GPU.
#   sudo bash ~/asr/deploy/install-docker-gpu.sh
# Then log out and back in (or open a new ssh session) so the docker group applies.
set -euo pipefail
USER_NAME="${SUDO_USER:-harmony}"

echo "== Docker (Ubuntu packages)"
apt-get update
apt-get install -y docker.io docker-compose-v2 curl gpg

echo "== NVIDIA Container Toolkit (NVIDIA's apt repository)"
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
  | gpg --dearmor --yes -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
curl -fsSL https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
  | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
  > /etc/apt/sources.list.d/nvidia-container-toolkit.list
apt-get update
apt-get install -y nvidia-container-toolkit
nvidia-ctk runtime configure --runtime=docker
systemctl enable --now docker
systemctl restart docker

echo "== let $USER_NAME run docker without sudo"
usermod -aG docker "$USER_NAME"

echo "== GPU check inside a container"
docker run --rm --gpus all ubuntu:24.04 nvidia-smi -L
echo
echo "Done. Log out and back in, then: docker ps"
