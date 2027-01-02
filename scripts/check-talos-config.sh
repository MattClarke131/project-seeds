#!/usr/bin/env bash
# Renders every node's Talos config with throwaway secrets and validates it.
# Needs tofu, and a talosctl at least as new as talos_version. Never touches real state.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/infrastructure/proxmox/opentofu"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# state.tf is left out so state stays in the temporary directory.
cp "$root"/{cluster,locals,providers,topology,variables}.tf "$root/.terraform.lock.hcl" "$work"
cat > "$work/check.tf" <<'TF'
output "configs" {
  sensitive = true
  value = merge(
    { for k, v in data.talos_machine_configuration.controlplane : "${k}-cp" => v.machine_configuration },
    { for k, v in data.talos_machine_configuration.worker : k => v.machine_configuration },
  )
}
TF

export TF_VAR_proxmox_host="https://127.0.0.1:8006" TF_VAR_proxmox_token_id="ci@pve!ci"
export TF_VAR_proxmox_token_secret="unused" TF_VAR_bootstrap_node_name="nicholas"

cd "$work"
tofu init -input=false -no-color > /dev/null
tofu apply -auto-approve -input=false -no-color \
  -target=data.talos_machine_configuration.controlplane \
  -target=data.talos_machine_configuration.worker > /dev/null
tofu output -json configs > configs.json

failed=0
count=0
for node in $(jq -r 'keys[]' configs.json); do
  jq -r --arg node "$node" '.[$node]' configs.json > "$node.yaml"
  # Nodes boot from the nocloud image, which is Talos's "cloud" mode.
  if result="$(talosctl validate --strict --mode cloud --config "$node.yaml" 2>&1)"; then
    echo "ok: $node"
  else
    echo "INVALID: $node"
    echo "$result"
    failed=1
  fi
  count=$((count + 1))
done

if [ "$count" -eq 0 ]; then
  echo "No configs were rendered"
  exit 1
fi
exit "$failed"
