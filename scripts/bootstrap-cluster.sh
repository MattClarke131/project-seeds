#!/usr/bin/env bash
# Bring up a new cluster: bootstrap Talos, install Cilium, then hand over to Flux.
# Safe to run again. Finished steps are skipped, and it stops if Flux already manages the cluster.
#
# Usage: scripts/bootstrap-cluster.sh <first control plane IP>
# Needs talosctl, kubectl, helm, yq, and a talosconfig for the new cluster.
set -euo pipefail

[ $# -eq 1 ] || { sed -n '2,6p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
node="$1"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cilium="$repo/infrastructure/kubernetes/cilium"
flux="$repo/clusters/eye-of-michael/flux-system"

die() { echo "ERROR: $*" >&2; exit 1; }
talos() { talosctl -n "$node" -e "$node" "$@"; }

retry() {
  local tries=60
  until "$@" > /dev/null 2>&1; do
    tries=$((tries - 1))
    [ "$tries" -gt 0 ] || die "timed out waiting for: $*"
    sleep 5
  done
}

# A node refuses to bootstrap just after boot, or when etcd already has data.
bootstrap_talos() {
  local result
  result="$(talos bootstrap 2>&1)" || grep -q AlreadyExists <<< "$result"
}

for tool in talosctl kubectl helm yq; do
  command -v "$tool" > /dev/null || die "$tool is not installed"
done

cluster="$(talosctl config info -o json | yq -p json '.context')"
echo "This bootstraps cluster '$cluster' at $node."
read -r -p "Type the cluster name to continue: " answer
[ "$answer" = "$cluster" ] || die "names do not match, nothing was changed"

echo "==> Talos"
retry bootstrap_talos

# A separate kubeconfig, so no step can reach the cluster in your current context.
export KUBECONFIG="$HOME/.kube/bootstrap-$cluster.yaml"
mkdir -p "$HOME/.kube"
retry talos kubeconfig "$KUBECONFIG" --force --merge=false
retry kubectl get --raw /readyz

# The GitRepository is the last thing this script creates, so it marks a finished bootstrap.
crd="$(kubectl get crd gitrepositories.source.toolkit.fluxcd.io --ignore-not-found -o name)"
if [ -n "$crd" ]; then
  source="$(kubectl get gitrepositories.source.toolkit.fluxcd.io -A -o name)"
  [ -z "$source" ] || die "Flux already manages this cluster, nothing to do"
fi

echo "==> Cilium"
# Flux adds the ServiceMonitor later. Its CRD does not exist on a new cluster.
yq '.spec.values' "$cilium/helmrelease.yaml" | helm upgrade --install cilium \
  "$(yq '.spec.chart.spec.chart' "$cilium/helmrelease.yaml")" \
  --repo "$(yq '.spec.url' "$cilium/helmrepository.yaml")" \
  --version "$(yq '.spec.chart.spec.version' "$cilium/helmrelease.yaml")" \
  --namespace kube-system --values - \
  --set hubble.metrics.serviceMonitor.enabled=false
retry kubectl wait node --all --for=condition=Ready --timeout=5s
kubectl get nodes

echo "==> Flux"
if ! kubectl get secret project-seeds-deploy-key -n flux-system > /dev/null 2>&1; then
  echo "Flux needs its deploy key. Create it with these steps, then run this script again:"
  echo "  export KUBECONFIG=$KUBECONFIG"
  echo "  clusters/eye-of-michael/README.md, section 'Deploy key'"
  exit 1
fi
kubectl apply --server-side -f "$flux/gotk-components.yaml"
kubectl wait crd --all --for=condition=Established --timeout=2m
kubectl apply --server-side -k "$flux"
kubectl wait deployment --all -n flux-system --for=condition=Available --timeout=5m

echo "Done. Flux now installs everything else."
echo "Apps that need hand-made secrets stay down until you create them."
