# Renders a minimal Cilium for Talos to install at bootstrap, because Flux needs a CNI
# to start. Values and version come from the HelmRelease, which Flux then takes over.
locals {
  cilium_dir     = "${path.module}/../../kubernetes/cilium"
  cilium_release = yamldecode(file("${local.cilium_dir}/helmrelease.yaml")).spec
  cilium_repo    = yamldecode(file("${local.cilium_dir}/helmrepository.yaml")).spec
}

data "helm_template" "cilium" {
  name         = local.cilium_release.releaseName
  namespace    = "kube-system"
  repository   = local.cilium_repo.url
  chart        = local.cilium_release.chart.spec.chart
  version      = local.cilium_release.chart.spec.version
  kube_version = local.kubernetes_version

  values = [
    yamlencode(local.cilium_release.values),
    # Hubble renders new certificates each time and needs the ServiceMonitor CRD.
    # Flux enables it later.
    yamlencode({
      hubble = {
        enabled = false
        relay   = { enabled = false }
      }
    }),
  ]
}
