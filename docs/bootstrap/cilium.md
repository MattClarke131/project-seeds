# Cluster bootstrap: Talos, Cilium and Flux

Run this after the Talos VMs are up. A new cluster has no pod networking, because the Talos config disables Flannel and kube-proxy. Flux needs networking to start, so Cilium goes in first.

`scripts/bootstrap-cluster.sh` bootstraps Talos, installs Cilium with the version and values Flux uses, then installs Flux. Flux adopts Cilium and manages it from then on.

## Bootstrap

1. Install the tools:
   ```bash
   brew install helm yq
   ```
2. Point `talosctl` at the new cluster. See [Terraform Configuration](./terraform.md).
3. Run the script with the IP of the first control plane:
   ```bash
   scripts/bootstrap-cluster.sh 10.0.10.30
   ```
   Expected: it stops at Flux and asks for the deploy key.
4. Create the [deploy key](../../clusters/eye-of-michael/README.md#deploy-key), then run the script again.
   Expected: `Done. Flux now installs everything else.`

The script writes its kubeconfig to `~/.kube/bootstrap-<cluster>.yaml` and leaves your current context alone.

## Verify

```bash
export KUBECONFIG=~/.kube/bootstrap-<cluster>.yaml
kubectl get nodes                                   # all Ready
kubectl get pods -n kube-system -l k8s-app=cilium   # one Running pod per node
kubectl get kustomizations -n flux-system           # Ready, except apps that wait for secrets
kubectl get svc -n ingress-nginx ingress-nginx-controller   # EXTERNAL-IP in 10.0.10.60-69
```

## Notes

- Talos rejects the `SYS_MODULE` capability. The HelmRelease sets explicit capability lists, so do not install with chart defaults.
- Pods created before Cilium (for example from an earlier CNI) keep stale networking. Delete them so they are recreated.
- Flux adopts the release once it reconciles `infrastructure/kubernetes/cilium/`. This also creates the Hubble ServiceMonitor.
- If Flux reconciles Cilium before the ServiceMonitor CRD exists, the upgrade fails. Once `kube-prometheus-stack` is Ready, retry it:
  ```bash
  flux reconcile helmrelease cilium -n kube-system --reset
  ```
