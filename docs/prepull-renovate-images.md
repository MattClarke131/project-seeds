# Pre-pulling images for Renovate PRs

Issue: #422. Status: phase 1 (real pulling) only.

## Why
- A `Recreate` Deployment or a StatefulSet stops its old pod before the new one starts. The image pull then happens during downtime.
- razlo's two workers share one SSD. Pulls there stalled disk I/O for about 9 seconds during the kube-prometheus-stack 94.x upgrade (#511).
- Renovate opens a PR about a day before it can auto-merge, which leaves time to pull ahead.
- Both CronJobs use US Eastern time: Renovate runs at 1am, and the pre-pull window is 3am to 6am.

## How it works
A CronJob (`infrastructure/kubernetes/ci-cd/prepull/`) runs every 10 minutes between 3am and 6am Eastern.

1. List open PRs labelled `renovate`.
2. Skip any PR whose head commit already has a green `prepull` status.
3. Find the PR's new image references.
   - Image bumps: compare every changed YAML file at the PR head and its merge base. A reference counts as new when it is in the head and not the base. This covers `image:` strings, `repository` plus `tag` pairs, and `--flag=registry/name:tag` container args.
   - Chart bumps: when a HelmRelease's chart or inline values change, run `helm template` for the old and new release. References in the new render and not the old one are new.
4. Pick the nodes for each image: the nodes already running the same repository, or every worker when none run it. Cordoned nodes are skipped.
5. Pull onto each node with a short-lived pod in `ci-cd`.
   - The pod's command does not exist, so the app never starts.
   - The kubelet pulls the image first. The pod then fails to start, which is the signal that the pull finished.
6. When every image is on every target node, post a green `prepull` commit status on the PR head.

A PR whose pulls are not all done gets no status, and the next run retries. Renovate rebases change a PR's head commit, so the next run pulls (quickly, since the images are present) and posts again.

## Pacing on razlo
- razlo nodes are those labelled `topology.eye-of-michael/physical-host=razlo`.
- Non-razlo nodes are pulled first. razlo comes last.
- Before each razlo pull, the job reads the host's I/O stall rate from Prometheus. At 30% or more it waits 60 seconds and rechecks, up to 5 tries, then skips razlo for the run. If Prometheus is unreachable, it skips razlo.
- Pulls run one at a time, with a 45 second pause after each razlo pull.
- A run pulls at most 4 images onto razlo. Later runs continue. Images already on the node do not count.
- Any node whose pull times out (15 minutes), or that still has a pull pod from an earlier run, gets no more pulls that run.
- Any node at 75% disk use or more on `/var` gets no pulls.
- A registry 429 stops further pulls from that registry for the run.

Tune these with env vars on the CronJob (see the top of `prepull.sh`).

## Image cleanup
Kubelet deletes unused images when a node's disk passes 60%, and stops at 50%. It keeps every image for its first 4 days on the node. The settings are in `infrastructure/proxmox/opentofu/cluster.tf` (#679).

- After 4 days, a pre-pulled image that never ran is among the first deleted. Its PR keeps the green status, and the upgrade downloads the image again.
- A kubelet restart resets every image's age, so that node cleans up nothing for the next 4 days.

## Phase 1 limits
- The job only posts green. It never posts pending or failure, so a broken job cannot block a PR.
- There is no Actions workflow, kick-off label, or dashboard yet (phases 2 and 3).
- Values from `valuesFrom` ConfigMaps or Secrets are not seen when rendering charts.
- `chartRef` (OCIRepository) releases are not rendered.

## Setup
Create the GitHub token Secret by hand (see `infrastructure/kubernetes/ci-cd/prepull/README.md`). Flux deploys the rest.

## Testing
- Dry run (analyses, pulls and posts nothing): create a Job from the CronJob with `DRY_RUN=1` and `WINDOW_START=0`, `WINDOW_END=24` in the env.
- Live pull with no status: the same, with `SKIP_STATUS=1` instead of `DRY_RUN=1`, and `ONLY_PR=<number>`.
