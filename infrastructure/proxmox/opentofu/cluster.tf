# Talos cluster configuration

# Generate Talos cluster secrets (PKI materials)
resource "talos_machine_secrets" "cluster" {
  talos_version = local.cluster_secrets_talos_version

  # Replacing this regenerates every CA and token, so state would no longer match the running cluster.
  lifecycle {
    prevent_destroy = true
  }
}

# Resolve each role's extension set into a Talos Image Factory schematic ID, fed into
# machine.install.image below - Talos resolves and pulls this itself at install/upgrade time.
data "http" "control_plane_schematic" {
  url    = "https://factory.talos.dev/schematics"
  method = "POST"
  request_headers = {
    "Content-Type" = "application/json"
  }
  request_body = jsonencode({
    customization = {
      systemExtensions = {
        officialExtensions = local.control_plane_extensions
      }
    }
  })
}

data "http" "worker_schematic" {
  url    = "https://factory.talos.dev/schematics"
  method = "POST"
  request_headers = {
    "Content-Type" = "application/json"
  }
  request_body = jsonencode({
    customization = {
      systemExtensions = {
        officialExtensions = local.worker_extensions
      }
    }
  })
}

locals {
  control_plane_install_image = "factory.talos.dev/installer/${jsondecode(data.http.control_plane_schematic.response_body).id}:${local.talos_version}"
  worker_install_image        = "factory.talos.dev/installer/${jsondecode(data.http.worker_schematic.response_body).id}:${local.talos_version}"

  # Kubelet's default of 85% is past the disk limit where prepull stops pulling (75%).
  # The minimum age keeps images that prepull downloaded for open PRs. See docs/prepull-renovate-images.md.
  kubelet_image_cleanup_patch = yamlencode({
    apiVersion = "v1alpha1"
    kind       = "KubeletConfig"
    config = {
      imageGCHighThresholdPercent = 60
      imageGCLowThresholdPercent  = 50
      imageMinimumGCAge           = "96h"
    }
  })
}

# Generate machine configuration for each control plane node
data "talos_machine_configuration" "controlplane" {
  for_each = local.control_plane_nodes

  cluster_name       = var.cluster_name
  cluster_endpoint   = local.cluster_endpoint
  machine_type       = "controlplane"
  machine_secrets    = talos_machine_secrets.cluster.machine_secrets
  talos_version      = local.talos_version
  kubernetes_version = local.kubernetes_version

  config_patches = [
    # Talos 1.14 generates these settings as separate documents and rejects the
    # same settings under v1alpha1 `machine` or `cluster`.
    yamlencode({
      apiVersion = "v1alpha1"
      kind       = "UnattendedInstallConfig"
      installer = {
        image = local.control_plane_install_image
      }
      provisioning = {
        diskSelector = {
          match = "disk.dev_path == \"/dev/sda\""
        }
      }
    }),
    yamlencode({
      apiVersion = "v1alpha1"
      kind       = "LinkAliasConfig"
      name       = "lan"
      selector = {
        match = "mac(link.permanent_addr) == \"${lower(each.value.mac_address)}\""
      }
    }),
    yamlencode({
      apiVersion = "v1alpha1"
      kind       = "LinkConfig"
      name       = "lan"
      addresses  = [{ address = "${each.value.ip_address}/24" }]
      routes     = [{ gateway = local.gateway_ip }]
    }),
    yamlencode({
      apiVersion = "v1alpha1"
      kind       = "Layer2VIPConfig"
      name       = local.cluster_vip
      link       = "lan"
    }),
    yamlencode({
      apiVersion  = "v1alpha1"
      kind        = "ResolverConfig"
      nameservers = [for ip in local.nameservers : { address = ip }]
    }),
    # Which Proxmox host this VM runs on, for anti-affinity across physical boxes.
    yamlencode({
      apiVersion = "v1alpha1"
      kind       = "KubeNodeConfig"
      labels = {
        "topology.${var.cluster_name}/physical-host" = each.value.proxmox_node
      }
    }),
    local.kubelet_image_cleanup_patch,
    # Talos binds these to 127.0.0.1 by default, so Prometheus cannot reach them.
    # See docs/adr/003-control-plane-metrics-exposure.md for the tradeoff.
    yamlencode({
      apiVersion = "v1alpha1"
      kind       = "KubeControllerManagerConfig"
      extraArgs = {
        "bind-address" = "0.0.0.0"
      }
    }),
    yamlencode({
      apiVersion = "v1alpha1"
      kind       = "KubeSchedulerConfig"
      extraArgs = {
        "bind-address" = "0.0.0.0"
      }
    }),
    # etcd has no document of its own in Talos 1.14.
    # A full node reboot is required to apply changes to etcd.
    yamlencode({
      cluster = {
        etcd = {
          extraArgs = {
            "listen-metrics-urls" = "http://0.0.0.0:2381"
          }
        }
      }
    }),
    # Cilium replaces kube-proxy and Flannel. A new cluster has no pod network
    # until Cilium is installed - see docs/bootstrap/cilium.md.
    yamlencode({
      apiVersion = "v1alpha1"
      kind       = "KubeProxyConfig"
      enabled    = false
    }),
    yamlencode({
      apiVersion = "v1alpha1"
      kind       = "KubeFlannelCNIConfig"
      "$patch"   = "delete"
    }),
    # Talos 1.12+ deprecated machine.network.hostname in favor of this
    # document - setting both makes config acquisition crash on a fresh
    # install ("static hostname is already set"). See issue #159.
    #
    # `auto = "off"` is required alongside `hostname` - the generated base
    # config already carries a HostnameConfig with auto = "stable", and this
    # patch merges into that same document rather than replacing it. Without
    # explicitly turning auto off, the merged document has both fields set
    # and fails validation on a genuinely fresh install ("'auto' and
    # 'hostname' cannot be set at the same time") - found validating #16's
    # generic-template approach on a scratch node. Talos's own
    # WithStaticHostname() helper (stdpatches.go) always pairs the two this
    # way; PR #209 missed it.
    yamlencode({
      apiVersion = "v1alpha1"
      kind       = "HostnameConfig"
      auto       = "off"
      hostname   = each.value.hostname
    })
  ]
}

# Talos client configuration for cluster access — rendered on demand via the
# `talosconfig` output (see outputs.tf), not written to disk automatically.
data "talos_client_configuration" "this" {
  cluster_name         = var.cluster_name
  client_configuration = talos_machine_secrets.cluster.client_configuration
  endpoints            = [local.bootstrap_node.ip_address]
  nodes                = [for node in local.control_plane_nodes : node.ip_address]
}

# Create ISO content for each control plane
resource "local_file" "user_data" {
  for_each = local.control_plane_nodes

  content         = data.talos_machine_configuration.controlplane[each.key].machine_configuration
  filename        = "${path.module}/iso-content/control-plane/${each.key}/user-data"
  file_permission = "0600"
}

resource "local_file" "meta_data" {
  for_each = local.control_plane_nodes

  content = yamlencode({
    "instance-id"    = each.value.hostname
    "local-hostname" = each.value.hostname
  })
  filename        = "${path.module}/iso-content/control-plane/${each.key}/meta-data"
  file_permission = "0600"
}

# Generate ISOs for each control plane node
resource "null_resource" "control_plane_iso" {
  for_each = local.control_plane_nodes

  triggers = {
    config_hash = sha256(data.talos_machine_configuration.controlplane[each.key].machine_configuration)
  }

  provisioner "local-exec" {
    command = "mkisofs -o ${path.module}/iso-content/control-plane/${each.key}-cp.iso -V cidata -r -J ${path.module}/iso-content/control-plane/${each.key}"
  }

  depends_on = [local_file.user_data, local_file.meta_data]
}

resource "null_resource" "upload_control_plane_iso" {
  for_each = local.control_plane_nodes

  triggers = {
    iso_hash = null_resource.control_plane_iso[each.key].id
  }

  provisioner "local-exec" {
    command = "scp ${path.module}/iso-content/control-plane/${each.key}-cp.iso root@${each.value.proxmox_node}:/var/lib/vz/template/iso/${each.key}-cp.iso"
  }

  depends_on = [null_resource.control_plane_iso]
}

# Generate machine configuration for each worker node
data "talos_machine_configuration" "worker" {
  for_each = local.worker_nodes

  cluster_name       = var.cluster_name
  cluster_endpoint   = local.cluster_endpoint
  machine_type       = "worker"
  machine_secrets    = talos_machine_secrets.cluster.machine_secrets
  talos_version      = local.talos_version
  kubernetes_version = local.kubernetes_version

  config_patches = [
    # Talos 1.14 generates these settings as separate documents and rejects the
    # same settings under v1alpha1 `machine` or `cluster`.
    yamlencode({
      apiVersion = "v1alpha1"
      kind       = "UnattendedInstallConfig"
      installer = {
        image = local.worker_install_image
      }
      provisioning = {
        diskSelector = {
          match = "disk.dev_path == \"/dev/sda\""
        }
      }
    }),
    yamlencode({
      apiVersion = "v1alpha1"
      kind       = "LinkAliasConfig"
      name       = "lan"
      selector = {
        match = "mac(link.permanent_addr) == \"${lower(each.value.mac_address)}\""
      }
    }),
    yamlencode({
      apiVersion = "v1alpha1"
      kind       = "LinkConfig"
      name       = "lan"
      addresses  = [{ address = "${each.value.ip_address}/24" }]
      routes     = [{ gateway = local.gateway_ip }]
    }),
    yamlencode({
      apiVersion  = "v1alpha1"
      kind        = "ResolverConfig"
      nameservers = [for ip in local.nameservers : { address = ip }]
    }),
    # Which Proxmox host this VM runs on, for anti-affinity across physical boxes.
    yamlencode({
      apiVersion = "v1alpha1"
      kind       = "KubeNodeConfig"
      labels = {
        "topology.${var.cluster_name}/physical-host" = each.value.proxmox_node
      }
    }),
    local.kubelet_image_cleanup_patch,
    # Talos 1.12+ deprecated machine.network.hostname in favor of this
    # document - setting both makes config acquisition crash on a fresh
    # install ("static hostname is already set"). See issue #159.
    #
    # `auto = "off"` is required alongside `hostname` - see the matching
    # comment on the control-plane config above.
    yamlencode({
      apiVersion = "v1alpha1"
      kind       = "HostnameConfig"
      auto       = "off"
      hostname   = each.value.hostname
    })
  ]
}

# Create ISO content for each worker
resource "local_file" "worker_user_data" {
  for_each = local.worker_nodes

  content         = data.talos_machine_configuration.worker[each.key].machine_configuration
  filename        = "${path.module}/iso-content/worker/${each.key}/user-data"
  file_permission = "0600"
}

resource "local_file" "worker_meta_data" {
  for_each = local.worker_nodes

  content = yamlencode({
    "instance-id"    = each.value.hostname
    "local-hostname" = each.value.hostname
  })
  filename        = "${path.module}/iso-content/worker/${each.key}/meta-data"
  file_permission = "0600"
}

# Generate ISOs for each worker node
resource "null_resource" "worker_iso" {
  for_each = local.worker_nodes

  triggers = {
    config_hash = sha256(data.talos_machine_configuration.worker[each.key].machine_configuration)
  }

  provisioner "local-exec" {
    command = "mkisofs -o ${path.module}/iso-content/worker/${each.key}-w.iso -V cidata -r -J ${path.module}/iso-content/worker/${each.key}"
  }

  depends_on = [local_file.worker_user_data, local_file.worker_meta_data]
}

resource "null_resource" "upload_worker_iso" {
  for_each = local.worker_nodes

  triggers = {
    iso_hash = null_resource.worker_iso[each.key].id
  }

  provisioner "local-exec" {
    command = "scp ${path.module}/iso-content/worker/${each.key}-w.iso root@${each.value.proxmox_node}:/var/lib/vz/template/iso/${each.key}-w.iso"
  }

  depends_on = [null_resource.worker_iso]
}
