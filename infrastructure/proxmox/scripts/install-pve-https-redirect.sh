#!/usr/bin/env bash
# Install and enable the Tailscale HTTPS (443 -> 8006) nftables redirect on
# Proxmox VE nodes so https://<node>.labmatt.com works without :8006.
#
# Uses an isolated nftables table (`inet pve_https_redirect`) scoped to
# `tailscale0` so it never interferes with pve-firewall and survives reboots.
#
# Usage:
#   # Run remotely against one or more SSH hosts (defaults to all 3 PVE nodes):
#   ./install-pve-https-redirect.sh [nicholas livio razlo]
#
#   # Or run directly on a Proxmox node as root:
#   ./install-pve-https-redirect.sh --local
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NFT_SRC="$SCRIPT_DIR/nftables-pve-https.conf"
UNIT_SRC="$SCRIPT_DIR/pve-https-redirect.service"

if [[ "${1:-}" == "--local" ]]; then
  install -m 0644 "$NFT_SRC" /etc/nftables-pve-https.conf
  install -m 0644 "$UNIT_SRC" /etc/systemd/system/pve-https-redirect.service
  systemctl daemon-reload
  systemctl enable pve-https-redirect.service
  # restart, not `enable --now`: that skips an already active unit, so a changed rule would not load
  systemctl restart pve-https-redirect.service
  nft list table inet pve_https_redirect
  exit 0
fi

HOSTS=("${@:-nicholas livio razlo}")
if [[ $# -eq 0 ]]; then
  HOSTS=(nicholas livio razlo)
fi

for host in "${HOSTS[@]}"; do
  echo "=== Installing pve-https-redirect on $host ==="
  scp -q "$NFT_SRC" "$host:/etc/nftables-pve-https.conf"
  scp -q "$UNIT_SRC" "$host:/etc/systemd/system/pve-https-redirect.service"
  ssh "$host" 'chmod 0644 /etc/nftables-pve-https.conf /etc/systemd/system/pve-https-redirect.service && systemctl daemon-reload && systemctl enable pve-https-redirect.service && systemctl restart pve-https-redirect.service && nft list table inet pve_https_redirect'
done
