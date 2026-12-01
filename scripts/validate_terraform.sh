#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}/terraform"

if ! command -v terraform >/dev/null 2>&1; then
  echo "terraform CLI not found in PATH." >&2
  exit 1
fi

echo "[1/3] Checking Terraform formatting..."
terraform fmt -check -recursive

echo "[2/3] Initializing Terraform modules (backend=false)..."
terraform init -backend=false -input=false

echo "[3/3] Validating Terraform configuration..."
terraform validate

if command -v checkov >/dev/null 2>&1; then
  echo "[Bonus] Running Checkov security scan..."
  checkov -d "${ROOT_DIR}/terraform" --quiet
else
  echo "Checkov not installed; skipping Checkov CLI check."
fi
