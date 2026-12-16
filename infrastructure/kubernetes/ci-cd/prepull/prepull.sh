#!/usr/bin/env bash
# Pre-pulls the container images of open Renovate PRs onto the nodes that will run them,
# then posts a green `prepull` commit status on each PR head. See README.md in this directory.
set -uo pipefail

REPO="${REPO:-MattClarke131/project-seeds}"
NAMESPACE="${NAMESPACE:-ci-cd}"
PROMETHEUS_URL="${PROMETHEUS_URL:-http://kube-prometheus-stack-prometheus.observability.svc.cluster.local:9090}"
# US Eastern as a POSIX TZ rule, because the image has no timezone database.
WINDOW_TZ="${WINDOW_TZ:-EST5EDT,M3.2.0,M11.1.0}"
WINDOW_START="${WINDOW_START:-3}"  # local hour, inclusive
WINDOW_END="${WINDOW_END:-6}"      # local hour, exclusive: no new pull starts after this
PULL_TIMEOUT="${PULL_TIMEOUT:-900}"
PULL_PAUSE="${PULL_PAUSE:-5}"
DISK_MAX_PCT="${DISK_MAX_PCT:-70}"
RAZLO_LABEL="${RAZLO_LABEL:-topology.eye-of-michael/physical-host=razlo}"
# Percent of the last 5 minutes razlo's host spent stalled on disk I/O (idle is about 1-16%, #511 hit about 60%).
DEFAULT_PRESSURE_QUERY='100 * rate(node_pressure_io_stalled_seconds_total{hostname="razlo-host"}[5m])'
RAZLO_PRESSURE_QUERY="${RAZLO_PRESSURE_QUERY:-$DEFAULT_PRESSURE_QUERY}"
RAZLO_PRESSURE_MAX="${RAZLO_PRESSURE_MAX:-30}"
RAZLO_PRESSURE_TRIES="${RAZLO_PRESSURE_TRIES:-5}"
RAZLO_PRESSURE_WAIT="${RAZLO_PRESSURE_WAIT:-60}"
RAZLO_PAUSE="${RAZLO_PAUSE:-45}"
RAZLO_MAX_PULLS="${RAZLO_MAX_PULLS:-4}"
DRY_RUN="${DRY_RUN:-0}"            # 1: analyse and log, but pull nothing and post nothing
ONLY_PR="${ONLY_PR:-}"             # a PR number, to test one PR
SKIP_STATUS="${SKIP_STATUS:-0}"    # 1: pull for real but post no status
WORK="${WORK:-/work}"

export HOME="$WORK" TMPDIR="$WORK/tmp"
export HELM_CACHE_HOME="$WORK/helm/cache" HELM_CONFIG_HOME="$WORK/helm/config" HELM_DATA_HOME="$WORK/helm/data"
mkdir -p "$TMPDIR" "$WORK/prs"

LABEL_KEY="app.kubernetes.io/name=prepull"
IMAGE_RE='^[A-Za-z0-9][A-Za-z0-9._/-]*(:[A-Za-z0-9_][A-Za-z0-9._-]*)?(@sha256:[a-f0-9]{64})?$'

log() { echo "$(date -u +%H:%M:%SZ) $*" >&2; }

in_window() {
  local h
  h=$((10#$(TZ="$WINDOW_TZ" date +%H)))
  ((h >= WINDOW_START && h < WINDOW_END))
}

gh_api() {
  curl -fsS --retry 2 -H "Authorization: Bearer ${GITHUB_TOKEN}" \
    -H "Accept: application/vnd.github+json" -H "X-GitHub-Api-Version: 2022-11-28" "$@"
}

prom() {
  curl -fsS --max-time 20 -G "$PROMETHEUS_URL/api/v1/query" --data-urlencode "query=$1" |
    jq -er '.data.result[0].value[1] // empty'
}

# Reads YAML documents on stdin and prints every image reference found: `image: ref` strings,
# {repository, tag} (optionally with registry) maps, and `--flag=registry/name:tag` container args.
images_in_yaml() {
  yq -o=json -I=0 '.' 2>/dev/null | jq -r '
    .. | objects |
    ( (.image? | strings),
      ( (.repository? | strings) as $r
        | (.tag? | select(. != null) | tostring) as $t
        | ((.registry? | strings | select(length > 0) | . + "/") // "") + $r + ":" + $t ),
      ( .args? | arrays[] | strings
        | capture("=(?<r>[A-Za-z0-9._-]+/[A-Za-z0-9._/-]+:[A-Za-z0-9._-]+(@sha256:[a-f0-9]{64})?)$")? | .r ) )' 2>/dev/null |
    grep -E "$IMAGE_RE" | grep -E ':[A-Za-z0-9_]|@sha256:' | sort -u
}

# --- Cluster inventory ---------------------------------------------------------------------

# "node<TAB>image" for every image a running pod has actually pulled. Pull pods don't count:
# one that timed out names an image that never arrived.
load_running_images() {
  kubectl get pods -A -o json | jq -r '
    .items[]
    | select(.status.phase == "Running" and .metadata.labels["app.kubernetes.io/name"] != "prepull")
    | .spec.nodeName as $n
    | [ (.status.containerStatuses // []) + (.status.initContainerStatuses // []) | .[]
        | select((.imageID // "") != "") | .name ] as $pulled
    | (.spec.containers + (.spec.initContainers // []))[]
    | select(.name as $c | $pulled | index($c))
    | "\($n)\t\(.image)"' |
    sort -u >"$WORK/running.tsv"
}

load_nodes() {
  # Ready, uncordoned nodes: name<TAB>role(worker|control-plane)<TAB>razlo(0|1)
  kubectl get nodes -o json | jq -r --arg razlo "${RAZLO_LABEL#*=}" --arg rk "${RAZLO_LABEL%%=*}" '
    .items[]
    | select(any(.status.conditions[]; .type == "Ready" and .status == "True") and .spec.unschedulable != true)
    | [.metadata.name,
       (if (.metadata.labels | has("node-role.kubernetes.io/control-plane")) then "control-plane" else "worker" end),
       (if .metadata.labels[$rk] == $razlo then "1" else "0" end)] | @tsv' >"$WORK/nodes.tsv"
}

# Repository without tag, digest or Docker Hub prefix.
image_repo() { sed -E 's/@.*//; s#:[^:/]*$##; s#^docker\.io/##; s#^library/##' <<<"$1"; }

# Nodes that should hold $1: those already running the same repository, else every worker.
target_nodes() {
  local repo n
  repo="$(image_repo "$1")"
  n="$(awk -F'\t' -v repo="$repo" '
        { img = $2; sub(/@.*/, "", img); sub(/:[^:\/]*$/, "", img); sub(/^docker\.io\//, "", img); sub(/^library\//, "", img)
          if (img == repo) print $1 }' "$WORK/running.tsv" | sort -u)"
  if [[ -z "$n" ]]; then
    awk -F'\t' '$2 == "worker" { print $1 }' "$WORK/nodes.tsv"
  else
    # Keep only Ready, uncordoned nodes.
    grep -Fxf <(cut -f1 "$WORK/nodes.tsv") <<<"$n" || true
  fi
}

node_is_razlo() { awk -F'\t' -v n="$1" '$1 == n && $3 == "1" { f = 1 } END { exit !f }' "$WORK/nodes.tsv"; }

# --- PR analysis ---------------------------------------------------------------------------

helm_repo_url() { # <sourceRef.name> <rev>: prints "type url"
  local match out
  while IFS= read -r match; do
    out="$(git -C "$WORK/repo" show "$match" 2>/dev/null |
      NAME="$1" yq -r 'select(.kind == "HelmRepository" and .metadata.name == strenv(NAME)) | (.spec.type // "default") + " " + .spec.url')"
    [[ -n "$out" ]] && { head -1 <<<"$out"; return 0; }
  done < <(git -C "$WORK/repo" grep -lE '^kind: HelmRepository' "$2" -- '*.yaml' '*.yml')
  return 1
}

# Prints the images a release ships. $1 = HelmRelease file, $2 = revision, $3 = revision to look repos up in.
render_chart_images() {
  local file="$1" rev="$2" head="$3" doc chart version src url type tmp
  tmp="$(mktemp -d "$TMPDIR/render.XXXXXX")"
  git -C "$WORK/repo" show "$rev:$file" >"$tmp/file.yaml" 2>/dev/null || { rm -rf "$tmp"; return 0; }
  yq -o=json -I=0 '. | select(.kind == "HelmRelease" and .spec.chart != null)' "$tmp/file.yaml" 2>/dev/null |
    while IFS= read -r doc; do
      chart="$(jq -r '.spec.chart.spec.chart' <<<"$doc")"
      version="$(jq -r '.spec.chart.spec.version' <<<"$doc")"
      src="$(jq -r '.spec.chart.spec.sourceRef.name' <<<"$doc")"
      jq '.spec.values // {}' <<<"$doc" >"$tmp/values.json"
      if ! url="$(helm_repo_url "$src" "$head")"; then
        log "WARN no HelmRepository '$src' found for chart $chart"
        echo "__ERROR__"
        continue
      fi
      type="${url%% *}"; url="${url#* }"
      local target=(--repo "$url" "$chart")
      [[ "$type" == "oci" ]] && target=("${url%/}/$chart")
      if ! helm template prepull "${target[@]}" --version "${version#v}" -f "$tmp/values.json" \
          --include-crds --kube-version "$KUBE_VERSION" >"$tmp/rendered.yaml" 2>"$tmp/helm.err"; then
        # Some charts publish the version with a leading v.
        if ! helm template prepull "${target[@]}" --version "$version" -f "$tmp/values.json" \
            --include-crds --kube-version "$KUBE_VERSION" >"$tmp/rendered.yaml" 2>"$tmp/helm.err"; then
          log "WARN helm template failed for $chart $version: $(head -c 300 "$tmp/helm.err")"
          echo "__ERROR__"
          continue
        fi
      fi
      images_in_yaml <"$tmp/rendered.yaml"
    done
  rm -rf "$tmp"
}

helm_releases() { # <file> <rev>: chart and values of each HelmRelease
  git -C "$WORK/repo" show "$2:$1" 2>/dev/null |
    yq -o=json -I=0 'select(.kind == "HelmRelease" and .spec.chart != null) | [.spec.chart, .spec.values]' 2>/dev/null || true
}

# Writes the new image refs of PR $1 (head $2, base $3) to $WORK/prs/$1.refs, or $WORK/prs/$1.error.
analyse_pr() {
  local pr="$1" head="$2" base="$3" out="$WORK/prs/$1" file
  : >"$out.refs.raw"; rm -f "$out.error"
  while IFS= read -r file; do
    [[ "$file" =~ \.ya?ml$ ]] || continue
    comm -13 \
      <(git -C "$WORK/repo" show "$base:$file" 2>/dev/null | images_in_yaml) \
      <(git -C "$WORK/repo" show "$head:$file" 2>/dev/null | images_in_yaml) >>"$out.refs.raw"
    # Values count too: a tag-only override changes images without changing the chart version.
    if [[ "$(helm_releases "$file" "$base")" != "$(helm_releases "$file" "$head")" ]]; then
      log "PR #$pr: HelmRelease changed in $file, rendering"
      local newimgs oldimgs
      newimgs="$(render_chart_images "$file" "$head" "$head")"
      oldimgs="$(render_chart_images "$file" "$base" "$head")"
      if grep -q '^__ERROR__$' <<<"$newimgs"; then echo "chart render failed for $file" >"$out.error"; continue; fi
      comm -13 <(grep -v '^__ERROR__$' <<<"$oldimgs" | sort -u) <(sort -u <<<"$newimgs") >>"$out.refs.raw"
    fi
  done < <(git -C "$WORK/repo" diff --name-only "$base" "$head")
  sort -u "$out.refs.raw" | grep -E "$IMAGE_RE" >"$out.refs" || : >"$out.refs"
}

# --- Pulling -------------------------------------------------------------------------------

declare -A PULL_RESULT BLOCKED_NODE BLOCKED_REGISTRY
RAZLO_PULLS=0

# True when the kubelet reported that pod $1 (a UID) found its image on the node already.
was_cached() {
  kubectl -n "$NAMESPACE" get events --field-selector "involvedObject.uid=$1,reason=Pulled" -o json 2>/dev/null |
    jq -e 'any(.items[]; .message | test("already present"))' >/dev/null
}

pod_name() { echo "prepull-$(printf '%s %s' "$1" "$2" | sha1sum | cut -c1-12)"; }

registry_of() { local first="${1%%/*}"; if [[ "$1" == */* && "$first" == *[.:]* ]]; then echo "$first"; else echo "docker.io"; fi; }

# Sets PULL_OUT to ok, fail or timeout. The pod's command never exists, so the container never starts the
# app: the kubelet pulls the image, then the container fails to run, which is all we need.
pull_on_node() {
  local node="$1" ref="$2" name state uid t=0 msg
  PULL_CACHED=0
  name="$(pod_name "$node" "$ref")"
  kubectl -n "$NAMESPACE" delete pod "$name" --ignore-not-found --wait=true >/dev/null 2>&1
  jq -n --arg name "$name" --arg node "$node" --arg ref "$ref" '{
      apiVersion: "v1", kind: "Pod",
      metadata: {name: $name, labels: {"app.kubernetes.io/name": "prepull"}, annotations: {"prepull/image": $ref}},
      spec: {
        nodeName: $node, restartPolicy: "Never", automountServiceAccountToken: false,
        securityContext: {runAsNonRoot: true, runAsUser: 65534, runAsGroup: 65534, seccompProfile: {type: "RuntimeDefault"}},
        containers: [{
          name: "pull", image: $ref, imagePullPolicy: "IfNotPresent", command: ["/prepull-never-exists"],
          securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: ["ALL"]}},
          resources: {requests: {cpu: "1m", memory: "4Mi"}, limits: {cpu: "100m", memory: "32Mi"}}
        }]
      }}' | kubectl -n "$NAMESPACE" create -f - >/dev/null 2>&1 || { PULL_OUT=fail; return; }
  while ((t < PULL_TIMEOUT)); do
    sleep 5; t=$((t + 5))
    state="$(kubectl -n "$NAMESPACE" get pod "$name" -o json 2>/dev/null)" || { log "pull pod $name vanished"; PULL_OUT=fail; return; }
    uid="$(jq -r '.metadata.uid' <<<"$state")"
    state="$(jq -r '
      (.status.containerStatuses[0].state // {}) as $s
      | if .status.phase == "Failed" and ((.status.containerStatuses // []) | length) == 0
        then "Rejected|" + (.status.reason // "") + " " + (.status.message // "")
        elif $s.waiting then ($s.waiting.reason // "Pending") + "|" + ($s.waiting.message // "")
        elif $s.running or $s.terminated then "pulled"
        else "Pending" end' <<<"$state")"
    case "$state" in
      pulled | CreateContainer* | RunContainerError*)
        was_cached "$uid" && PULL_CACHED=1
        kubectl -n "$NAMESPACE" delete pod "$name" --wait=false >/dev/null 2>&1; PULL_OUT=ok; return ;;
      Rejected* | ErrImagePull* | ImagePullBackOff* | InvalidImageName* | ErrImageNeverPull*)
        msg="${state#*|}"
        log "pull of $ref on $node failed: ${msg:0:300}"
        if [[ "$msg" == *429* || "$msg" == *toomanyrequests* ]]; then BLOCKED_REGISTRY["$(registry_of "$ref")"]=1; fi
        kubectl -n "$NAMESPACE" delete pod "$name" --wait=false >/dev/null 2>&1; PULL_OUT=fail; return ;;
    esac
  done
  # Keep the pod: it shows the node is still busy, and the next run skips the node while it exists.
  PULL_OUT=timeout
}

disk_used_pct() { prom "100 * (1 - node_filesystem_avail_bytes{hostname=\"$1\",mountpoint=\"/var\",job=\"node-exporter\"} / node_filesystem_size_bytes{hostname=\"$1\",mountpoint=\"/var\",job=\"node-exporter\"})"; }

# Waits for razlo's disk I/O stall to drop below the threshold. Returns 1 to skip razlo for this run.
razlo_calm() {
  local i p
  for ((i = 1; i <= RAZLO_PRESSURE_TRIES; i++)); do
    if ! p="$(prom "$RAZLO_PRESSURE_QUERY")"; then log "razlo: Prometheus unreachable, skipping razlo"; return 1; fi
    if awk -v p="$p" -v m="$RAZLO_PRESSURE_MAX" 'BEGIN { exit !(p < m) }'; then return 0; fi
    log "razlo: I/O stall ${p}% >= ${RAZLO_PRESSURE_MAX}%, waiting (try $i/$RAZLO_PRESSURE_TRIES)"
    ((i < RAZLO_PRESSURE_TRIES)) && sleep "$RAZLO_PRESSURE_WAIT"
  done
  log "razlo: I/O stall stayed high, skipping razlo for this run"
  return 1
}

# Pulls $2 onto $1 if allowed. Sets PULL_RESULT[node|ref] to ok, or a reason it is incomplete.
ensure_image() {
  local node="$1" ref="$2" key="$1|$2" pct res razlo=0
  [[ -n "${PULL_RESULT[$key]:-}" ]] && return
  node_is_razlo "$node" && razlo=1

  if awk -F'\t' -v n="$node" -v r="$ref" '$1 == n && $2 == r { f = 1 } END { exit !f }' "$WORK/running.tsv"; then
    PULL_RESULT[$key]=ok; return
  fi
  if ! in_window; then PULL_RESULT[$key]="outside window"; return; fi
  if [[ -n "${BLOCKED_NODE[$node]:-}" ]]; then PULL_RESULT[$key]="node busy"; return; fi
  if [[ -n "${BLOCKED_REGISTRY[$(registry_of "$ref")]:-}" ]]; then PULL_RESULT[$key]="registry rate-limited"; return; fi
  if ((razlo)); then
    if ((RAZLO_PULLS >= RAZLO_MAX_PULLS)); then PULL_RESULT[$key]="razlo cap reached"; return; fi
    if [[ -n "${BLOCKED_NODE[razlo-calm]:-}" ]] || ! razlo_calm; then BLOCKED_NODE[razlo-calm]=1; PULL_RESULT[$key]="razlo busy"; return; fi
  fi
  if pct="$(disk_used_pct "$node")"; then
    if awk -v p="$pct" -v m="$DISK_MAX_PCT" 'BEGIN { exit !(p >= m) }'; then
      log "$node disk at ${pct}%, not pulling $ref"; PULL_RESULT[$key]="node disk full"; return
    fi
  else
    log "WARN no disk reading for $node, pulling anyway"
  fi
  if [[ "$DRY_RUN" == 1 ]]; then log "DRY RUN: would pull $ref on $node"; PULL_RESULT[$key]="dry run"; return; fi

  log "pulling $ref on $node"
  pull_on_node "$node" "$ref"; res="$PULL_OUT"
  case "$res" in
    ok) PULL_RESULT[$key]=ok ;;
    timeout) BLOCKED_NODE[$node]=1; log "pull of $ref on $node timed out, leaving $node alone this run"; PULL_RESULT[$key]="pull timed out" ;;
    *) PULL_RESULT[$key]="pull failed" ;;
  esac
  # An image already on the node cost no disk I/O. Counting it would let re-checks use up the cap every run.
  [[ "$res" == ok && "$PULL_CACHED" == 1 ]] && return
  if ((razlo)); then RAZLO_PULLS=$((RAZLO_PULLS + 1)); sleep "$RAZLO_PAUSE"; else sleep "$PULL_PAUSE"; fi
}

# Deletes finished pull pods from earlier runs. A node with a pod still pulling counts as busy.
reap_old_pods() {
  local name node age pulling
  while IFS=$'\t' read -r name node age pulling; do
    if [[ "$pulling" == true && "$age" -lt 3600 ]]; then
      log "node $node still has pull pod $name, skipping it this run"; BLOCKED_NODE[$node]=1
    else
      kubectl -n "$NAMESPACE" delete pod "$name" --wait=false >/dev/null 2>&1
    fi
  done < <(kubectl -n "$NAMESPACE" get pods -l "$LABEL_KEY" -o json | jq -r '
    .items[] | [.metadata.name, .spec.nodeName,
      (now - (.metadata.creationTimestamp | fromdateiso8601) | floor),
      (.metadata.deletionTimestamp == null and .status.phase == "Pending"
        and ((.status.containerStatuses[0].state.waiting.reason // "") | test("^(CreateContainer|RunContainer)") | not))] | @tsv')
}

post_status() { # <sha> <description>
  [[ "$DRY_RUN" == 1 || "$SKIP_STATUS" == 1 ]] && { log "not posting green status on $1: $2"; return; }
  jq -n --arg d "${2:0:140}" '{state: "success", context: "prepull", description: $d}' |
    gh_api -X POST "https://api.github.com/repos/$REPO/statuses/$1" -d @- >/dev/null || { log "WARN could not post status on $1"; return 1; }
}

# --- Main ----------------------------------------------------------------------------------

check_environment() {
  local tool
  for tool in curl git helm jq yq kubectl base64 sha1sum; do
    command -v "$tool" >/dev/null || { log "missing tool: $tool"; return 1; }
  done
  # Without tzdata, date silently reports UTC and the window check would be hours off.
  if [[ "$WINDOW_TZ" != UTC && "$(TZ="$WINDOW_TZ" date +%Z)" == UTC ]]; then
    log "no timezone data for $WINDOW_TZ"; return 1
  fi
}

main() {
  check_environment || return 1
  if ! in_window; then log "outside the $WINDOW_START:00-$WINDOW_END:00 $WINDOW_TZ window, nothing to do"; return 0; fi
  [[ -n "${GITHUB_TOKEN:-}" ]] || { log "GITHUB_TOKEN is not set"; return 1; }

  KUBE_VERSION="$(kubectl version -o json | jq -r '.serverVersion.gitVersion')"
  load_nodes && load_running_images && [[ -s "$WORK/nodes.tsv" ]] || { log "could not read nodes and pods"; return 1; }
  reap_old_pods

  log "cloning $REPO"
  git -c "http.extraHeader=Authorization: Basic $(printf 'x-access-token:%s' "$GITHUB_TOKEN" | base64 | tr -d '\n')" \
    clone --quiet --no-checkout "https://github.com/$REPO.git" "$WORK/repo" || { log "clone failed"; return 1; }
  git -C "$WORK/repo" config http.extraHeader "Authorization: Basic $(printf 'x-access-token:%s' "$GITHUB_TOKEN" | base64 | tr -d '\n')"

  local prs
  prs="$(gh_api "https://api.github.com/repos/$REPO/pulls?state=open&per_page=100" |
    jq -r '.[] | select(any(.labels[]; .name == "renovate")) | [.number, .head.sha] | @tsv')" || { log "could not list PRs"; return 1; }
  [[ -n "$ONLY_PR" ]] && prs="$(awk -F'\t' -v n="$ONLY_PR" '$1 == n' <<<"$prs")"

  local pr sha base todo=()
  while IFS=$'\t' read -r pr sha; do
    [[ -n "$pr" ]] || continue
    if gh_api "https://api.github.com/repos/$REPO/commits/$sha/status?per_page=100" |
        jq -e 'any(.statuses[]; .context == "prepull" and .state == "success")' >/dev/null; then
      log "PR #$pr: already green"; continue
    fi
    git -C "$WORK/repo" fetch --quiet origin "refs/pull/$pr/head" "+main:refs/remotes/origin/main" 2>/dev/null || { log "PR #$pr: fetch failed"; continue; }
    base="$(git -C "$WORK/repo" merge-base origin/main "$sha" 2>/dev/null)" || { log "PR #$pr: no merge base"; continue; }
    analyse_pr "$pr" "$sha" "$base"
    if [[ -f "$WORK/prs/$pr.error" ]]; then log "PR #$pr: analysis failed: $(cat "$WORK/prs/$pr.error")"; continue; fi
    log "PR #$pr: $(wc -l <"$WORK/prs/$pr.refs") new image(s): $(tr '\n' ' ' <"$WORK/prs/$pr.refs")"
    echo "$sha" >"$WORK/prs/$pr.sha"
    todo+=("$pr")
  done <<<"$prs"

  if ((${#todo[@]} == 0)); then log "no PRs to pre-pull"; return 0; fi

  # Non-razlo nodes first, razlo last.
  local n ref
  for razlo_pass in 0 1; do
    for pr in "${todo[@]}"; do
      while IFS= read -r ref; do
        [[ -n "$ref" ]] || continue
        while IFS= read -r n; do
          [[ -n "$n" ]] || continue
          node_is_razlo "$n" && [[ $razlo_pass == 0 ]] && continue
          node_is_razlo "$n" || { [[ $razlo_pass == 1 ]] && continue; }
          ensure_image "$n" "$ref"
        done < <(target_nodes "$ref")
      done <"$WORK/prs/$pr.refs"
    done
  done

  local done_all count
  for pr in "${todo[@]}"; do
    done_all=1; count=0
    while IFS= read -r ref; do
      [[ -n "$ref" ]] || continue
      while IFS= read -r n; do
        [[ -n "$n" ]] || continue
        count=$((count + 1))
        if [[ "${PULL_RESULT[$n|$ref]:-}" != ok ]]; then
          done_all=0; log "PR #$pr: $ref on $n incomplete (${PULL_RESULT[$n|$ref]:-not attempted})"
        fi
      done < <(target_nodes "$ref")
    done <"$WORK/prs/$pr.refs"
    [[ -s "$WORK/prs/$pr.refs" && $count -eq 0 ]] && { done_all=0; log "PR #$pr: no node to pull to"; }
    if ((done_all)); then
      local msg="nothing to pre-pull"
      ((count > 0)) && msg="$count image/node pair(s) present"
      post_status "$(cat "$WORK/prs/$pr.sha")" "$msg" && log "PR #$pr: green"
    else
      log "PR #$pr: left without a status, retrying next run"
    fi
  done
}

[[ "${BASH_SOURCE[0]}" == "$0" ]] && main "$@"
