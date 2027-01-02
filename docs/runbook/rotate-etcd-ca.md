# Rotate the etcd and Aggregator CAs

Replace the CA that etcd and the API servers use to trust each other, and the CA that API servers use to reach `metrics-server`. Each control plane reboots three times, one at a time, so etcd keeps quorum. Expect short API blips, not an outage. Plan on 30 to 45 minutes. Avoid 03:00 (etcd backup) and 17:00 (disk stalls on `razlo`).

This does not rotate the Talos or Kubernetes CAs, the secretbox key, or the join tokens.

## How it works

etcd accepts every CA in its trust file. Talos signs with the first one, so each pass changes the file's contents:

| Pass | Signs with | Trusts |
| --- | --- | --- |
| 1 | old | old and new |
| 2 | new | new and old |
| 3 | new | new |

Finish each pass on all three nodes before starting the next. Skipping pass 1 locks out the first node.

- **Tested:** all three passes ran on a local three-member etcd 3.7.3 cluster with no failed writes. The patches pass Talos config validation.
- **Not tested:** the same passes on Talos nodes. Pass 1 on `nicholas` is the first real test, and etcd survives if that node fails.

## Step 0: preflight

Complete the [preflight checklist](preflight-checklist.md) with `--host all`, including the etcd snapshot. Skip the ZFS snapshots, because this does not touch stored data.

Do not rebuild a node until step 5 is done. It would boot with the old CAs.

## Step 1: prepare

Files in this directory hold private keys. Do not print them. Run every command through step 4 in this directory, in one terminal.

1. Back up the OpenTofu state, from the repo root.
   ```bash
   umask 077 && mkdir ~/ca-rotation
   infrastructure/proxmox/opentofu/tofu.sh state pull > ~/ca-rotation/state.old.json
   cd ~/ca-rotation
   ```
   Expected: `state.old.json` is not empty.
2. Define the helpers.
   ```bash
   CPS=10.0.10.30,10.0.10.40,10.0.10.50

   # Build a patch from: output file, signing bundle, and an optional second CA to trust.
   mkpatch() {
     local out=$1 sign=$2 also=$3 etcd agg
     etcd=$(for b in $sign $also; do yq '.certs.etcd.crt | @base64d' $b.yaml; done | grep . | base64 | tr -d '\n')
     agg=$(for b in $sign $also; do yq '.certs.k8saggregator.crt | @base64d' $b.yaml; done | grep . | base64 | tr -d '\n')
     E=$etcd A=$agg yq '{"cluster":{"etcd":{"ca":{"crt":strenv(E),"key":.certs.etcd.key}},"aggregatorCA":{"crt":strenv(A),"key":.certs.k8saggregator.key}}}' $sign.yaml >| $out
   }

   # Sign an etcd client certificate with the given bundle's CA.
   mkclient() {
     yq '.certs.etcd.crt | @base64d' $1.yaml >| $1-ca.crt
     yq '.certs.etcd.key | @base64d' $1.yaml >| $1-ca.key
     openssl ecparam -name prime256v1 -genkey -noout -out $1-client.key
     openssl req -new -key $1-client.key -subj /CN=rotation-test -out $1-client.csr
     echo 'extendedKeyUsage=clientAuth' >| ext.cnf
     openssl x509 -req -in $1-client.csr -CA $1-ca.crt -CAkey $1-ca.key -CAcreateserial \
       -days 2 -extfile ext.cnf -out $1-client.crt
   }

   # Show which CA signed each etcd member's certificate, and which client certificates it accepts.
   check_etcd() {
     local ip ca signed accepts
     for ip in 10.0.10.30 10.0.10.40 10.0.10.50; do
       signed=none accepts=
       openssl s_client -connect $ip:2379 </dev/null 2>/dev/null | openssl x509 >| leaf.crt 2>/dev/null
       for ca in old new; do
         openssl verify -CAfile $ca-ca.crt leaf.crt >/dev/null 2>&1 && signed=$ca
         curl -sk -m 5 -o /dev/null --cert $ca-client.crt --key $ca-client.key https://$ip:2379/version && accepts="$accepts $ca"
       done
       echo "$ip signed by: $signed, accepts:$accepts"
     done
   }
   ```
   Expected: no output.
3. Save the old keys, create the new ones, and build the patches. `pass0.yaml` is the rollback.
   ```bash
   talosctl -n 10.0.10.50 get machineconfig v1alpha1 -o jsonpath='{.spec}' > controlplane.old.yaml
   grep -c ' aggregatorCA:' controlplane.old.yaml
   talosctl gen secrets --from-controlplane-config controlplane.old.yaml -o old.yaml
   talosctl gen secrets --talos-version v1.14.6 -o new.yaml
   mkpatch pass0.yaml old
   mkpatch pass1.yaml old new
   mkpatch pass2.yaml new old
   mkpatch pass3.yaml new
   mkclient old && mkclient new
   ```
   Expected: `grep` prints `1`. Stop if it prints `0`: the node uses a `KubeAggregatorCAConfig` document, and these patches do not fit it.
4. Validate the patches without touching a node.
   ```bash
   for p in 0 1 2 3; do
     talosctl machineconfig patch controlplane.old.yaml -p @pass$p.yaml -o check$p.yaml > /dev/null
     talosctl validate -c check$p.yaml -m metal
   done
   ```
   Expected: four lines ending in `is valid for metal mode`.
5. Record the starting point.
   ```bash
   check_etcd
   talosctl -n $CPS etcd status
   ```
   Expected: all three nodes show `signed by: old, accepts: old`, and three members are in step with no errors.

## Step 2: pass 1, trust both CAs

Repeat for each node, in this order. `nicholas` goes first because `livio` and `razlo` can hold etcd without it.

| Order | Node | `<ip>` | `<other-ip>` |
| --- | --- | --- | --- |
| 1 | `k8s-nicholas-cp` | `10.0.10.30` | `10.0.10.40` |
| 2 | `k8s-livio-cp` | `10.0.10.40` | `10.0.10.50` |
| 3 | `k8s-razlo-cp` | `10.0.10.50` | `10.0.10.40` |

1. Stage the patch. Nothing changes until the reboot. The output can contain keys, so it goes to a file.
   ```bash
   talosctl -n <ip> patch mc --mode=staged -p @pass1.yaml >| stage.log 2>&1; echo "exit $?"
   ```
   Expected: `exit 0`.
2. Drain the node. This moves CoreDNS off it. If `etcd status` shows the node is the leader, hand that over too.
   ```bash
   kubectl drain <node> --ignore-daemonsets --delete-emptydir-data --timeout=5m
   talosctl -n <ip> etcd forfeit-leadership
   ```
   Expected: `node/<node> drained`.
3. Reboot. A node cannot proxy its own reboot, so go through another one.
   ```bash
   talosctl -n <ip> -e <other-ip> reboot
   ```
   Expected: the node reports it is back within a few minutes.
4. Check, then uncordon.
   ```bash
   talosctl -n $CPS etcd status
   talosctl -n $CPS etcd alarm list
   check_etcd
   kubectl uncordon <node>
   kubectl get pods -A | grep -v -E 'Running|Completed'
   ```
   Expected: three members in step with no errors or alarms, this node shows the result for the pass, and the pod list empties.

   | Pass | `check_etcd` result |
   | --- | --- |
   | 1 | `signed by: old, accepts: old new` |
   | 2 | `signed by: new, accepts: old new` |
   | 3 | `signed by: new, accepts: new` |

**Do not start the next node until every check passes.** With two members down, the API stops.

## Step 3: pass 2, sign with the new CA

Confirm that `check_etcd` shows the pass 1 result on all three nodes. Then repeat step 2 with `pass2.yaml`.

## Step 4: pass 3, drop the old CA

Confirm that `check_etcd` shows the pass 2 result on all three nodes. Then repeat step 2 with `pass3.yaml`.

Expected at the end: all three nodes show `signed by: new, accepts: new`. The leaked etcd CA no longer works.

## Step 5: update OpenTofu

From the repo root, follow steps 4 and 5 of [Rotate the Talos API CA](rotate-talos-api-ca.md). They import the running secrets into state and rebuild the boot ISOs.

Expected: the final plan shows `No changes`.

## Step 6: remove the old CAs from the shared trust list

The API servers publish trusted CAs in a ConfigMap that `metrics-server` reads. They add new CAs but keep old ones. It still lists the Kubernetes CA that was replaced on 2026-12-29. Delete it, and the API servers write a clean copy.

```bash
kubectl delete configmap extension-apiserver-authentication -n kube-system
sleep 90
for key in client-ca-file requestheader-client-ca-file; do
  echo "$key: $(kubectl get configmap extension-apiserver-authentication -n kube-system -o json \
    | jq -r --arg k $key '.data[$k]' | grep -c BEGIN)"
done
kubectl rollout restart deployment metrics-server -n observability
kubectl rollout status deployment metrics-server -n observability
kubectl top nodes
```

Expected: `1` for each key, then usage for all nine nodes.

## Step 7: finish

1. Take a new snapshot, from the repo root.
   ```bash
   infrastructure/kubernetes/etcd-backup/snapshot-now.sh
   ```
   Expected: the script ends with `OK: job/pre-change-<timestamp> completed`.
2. Delete the keys. This removes the rollback, so finish every other step first.
   ```bash
   rm -rf ~/ca-rotation
   ```
   Expected: no output.

## If it fails

`talosctl` works without etcd or the Kubernetes API, so every option below works during an outage. Use node IPs, because the VIP depends on etcd.

- **One node does not rejoin within 15 minutes:** stop. Do not touch the other two. Stage the previous pass's patch on that node and reboot it. For pass 1, that is `pass0.yaml`.
- **Two nodes are down:** the API is down. Bring back the node that was not being changed first. Then fix the other one as above.
- **Rolling back after a finished pass:** go back one pass at a time, on all three nodes. Do not jump from pass 3 to pass 0, because the nodes would stop trusting each other.
- **etcd data is damaged:** restore the snapshot from step 0 with the [etcd-backup README](../../infrastructure/kubernetes/etcd-backup/README.md). This loses cluster changes made since then.
