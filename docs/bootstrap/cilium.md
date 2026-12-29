# Cilium CNI

Talos installs Cilium when the cluster bootstraps, because Flux needs pod networking to start. Flux then takes over the release.

`infrastructure/proxmox/opentofu/cilium.tf` renders the bootstrap copy from `infrastructure/kubernetes/cilium/helmrelease.yaml` and leaves out Hubble. Flux adds Hubble, the LoadBalancer IP pool and the L2 announcement policy.

## Bootstrap

1. Bootstrap the first control plane:
   ```bash
   talosctl bootstrap -n 10.0.10.30   # skip if already bootstrapped
   ```
2. Confirm that the nodes become Ready:
   ```bash
   kubectl get nodes                                   # all Ready
   kubectl get pods -n kube-system -l k8s-app=cilium   # one Running pod per node
   ```

## Verify after Flux is running

```bash
kubectl get helmrelease cilium -n kube-system               # Ready
kubectl get svc -n ingress-nginx ingress-nginx-controller   # EXTERNAL-IP in 10.0.10.60-69
```

If Flux reconciles Cilium before the ServiceMonitor CRD exists, the install fails. Once `kube-prometheus-stack` is Ready, retry it:

```bash
flux reconcile helmrelease cilium -n kube-system --reset
```

## Notes

- Talos rejects the `SYS_MODULE` capability. The HelmRelease sets explicit capability lists, so do not install with chart defaults.
- Change Cilium only in the HelmRelease. `tofu apply` then updates the boot ISOs for new clusters.
- `talosctl upgrade-k8s` also applies the inline manifests stored on the control planes, which can be older than the version Flux runs. Preview it with `--dry-run` first.
