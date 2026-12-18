# prepull

Pre-pulls images for open Renovate PRs so `Recreate` and StatefulSet rollouts do not wait on a pull. The design, pacing rules and limits are in [docs/prepull-renovate-images.md](../../../../docs/prepull-renovate-images.md).

## Layout
- `prepull.sh`: the job. Kustomize turns it into the `prepull-script` ConfigMap.
- `cronjob.yaml`: runs it every 10 minutes from 3am to 6am Eastern.
- `rbac.yaml`: `prepull` ServiceAccount. It creates and deletes pods and reads events in `ci-cd`, and lists nodes and pods cluster-wide.

## GitHub token
The CronJob reads `prepull-github-token` (key `token`). Create it by hand, never in git. Use a **fine-grained** token for this repository only, with:
- Commit statuses: Read and write
- Pull requests: Read-only
- Contents: Read-only
- Metadata: Read-only (included automatically)

```
kubectl create secret generic prepull-github-token \
  --from-literal=token=<PAT> \
  -n ci-cd
```

Rotate it before it expires, the same way as the Renovate token (see `../renovate/README.md`).
