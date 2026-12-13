# agentgateway

[agentgateway](https://agentgateway.dev) is a Kubernetes Gateway API proxy for agent traffic. This is the bare install: one gateway with no routes, backends or authentication.

## Layout
- **`controller/`**: namespace, both Helm charts (CRDs, then controller) and the controller's network policy. Flux Kustomization `agentgateway`, which waits for `envoy-gateway`.
- **`gateway/`**: the `agent-gateway` Gateway, its proxy settings and network policy. Flux Kustomization `agentgateway-gateway`, which waits for the first so the CRDs exist.

## Gateway API version
The CRDs come from envoy-gateway. Check [agentgateway's supported versions](https://agentgateway.dev/docs/kubernetes/latest/release-notes/versions/) before bumping either chart:

```bash
kubectl get crd gateways.gateway.networking.k8s.io -o yaml | grep bundle-version
```

## Adding a route
The proxy accepts no in-cluster traffic and reaches no backends. A new route needs:
- Authentication on the Gateway.
- Ingress and egress rules in `gateway/networkpolicy.yaml`.

## Checking it
```bash
kubectl get gatewayclass agentgateway
kubectl -n agents get gateway,pods,svc
kubectl -n agents port-forward svc/agent-gateway 8080:8080
# In another terminal; expect 404 (no routes).
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/
```
