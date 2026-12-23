# Only the container. AdGuard Home itself is installed inside it separately.
resource "proxmox_virtual_environment_container" "adguard" {
  description  = "AdGuard Home - DNS for the house"
  node_name    = var.proxmox_node.name
  vm_id        = 101
  unprivileged = true

  started       = true
  start_on_boot = true

  # DNS comes up before Home Assistant, which has no explicit order.
  startup {
    order = 1
  }

  # Debian's systemd uses namespaces to sandbox its services.
  features {
    nesting = true
  }

  cpu {
    cores = 1
  }

  # A limit, not a reservation.
  memory {
    dedicated = var.proxmox_node.adguard.memory_mb
    swap      = 256
  }

  disk {
    datastore_id = "local"
    size         = var.proxmox_node.adguard.disk_gb
  }

  network_interface {
    name   = "eth0"
    bridge = "vmbr0"
    # Fixed so the router reservation survives rebuilding the container.
    mac_address = "BC:24:11:00:00:53"
  }

  operating_system {
    template_file_id = var.debian_template
    type             = "debian"
  }

  initialization {
    hostname = "adguard"

    # The container can't rely on its own AdGuard for DNS.
    dns {
      servers = ["9.9.9.9", "149.112.112.112"]
    }

    ip_config {
      ipv4 {
        address = "${var.proxmox_node.adguard.ip_address}/24"
        gateway = var.lan_gateway
      }
    }

    user_account {
      keys = [var.ssh_public_key]
    }
  }
}
