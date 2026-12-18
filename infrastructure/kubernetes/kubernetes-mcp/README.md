# kubernetes-mcp

[kubernetes-mcp-server](https://github.com/containers/kubernetes-mcp-server) in read-only mode. Agents reach it through [agentgateway](../agentgateway/README.md) at `/kubernetes/mcp`, which also lists the manual Secret steps.

## What it can read
- **Allowed:** `get`, `list` and `watch` on the API groups in [rbac.yaml](rbac.yaml), including pod logs.
- **Denied:** Secrets, exec, port-forward and every `proxy` subresource.
- **Caution:** pod logs, ConfigMaps and resource specs can still hold sensitive values.

A new CRD group stays unreadable until you add it to `rbac.yaml`.

## Tokens
Each request must carry a bearer token, and the API server authorizes it. agentgateway sends the `kubernetes-mcp` ServiceAccount's token.

That token does not expire. To rotate it, delete the `kubernetes-mcp-token` Secret in `kubernetes-mcp`, run `flux reconcile kustomization kubernetes-mcp`, then recreate the copy in `agents`.

## Checking access
```bash
SA=system:serviceaccount:kubernetes-mcp:kubernetes-mcp
kubectl auth can-i list pods -A --as=$SA      # yes
kubectl auth can-i list secrets -A --as=$SA   # no
kubectl auth can-i get nodes/proxy --as=$SA   # no
```
