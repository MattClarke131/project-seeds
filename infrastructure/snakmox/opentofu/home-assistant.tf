# The VM already exists. This adopts it into state instead of creating a second one.
import {
  to = proxmox_virtual_environment_vm.home_assistant
  id = "${var.proxmox_node.name}/${var.vm_id}"
}

resource "proxmox_virtual_environment_vm" "home_assistant" {
  name      = "home-assistant"
  node_name = var.proxmox_node.name
  vm_id     = var.vm_id

  bios          = "ovmf"
  machine       = "q35"
  scsi_hardware = "virtio-scsi-pci"
  boot_order    = ["scsi0"]
  on_boot       = true

  # Never restart Home Assistant as a side effect of an apply.
  reboot_after_update = false

  agent {
    enabled = true
  }

  cpu {
    cores = var.proxmox_node.home_assistant.cores
    type  = "host"
  }

  memory {
    dedicated = var.proxmox_node.home_assistant.memory_mb
  }

  efi_disk {
    datastore_id      = "local"
    file_format       = "raw"
    pre_enrolled_keys = false
    type              = "4m"
  }

  # Holds all of Home Assistant's data (vm-100-disk-2.raw).
  disk {
    datastore_id = "local"
    interface    = "scsi0"
    file_format  = "raw"
    size         = var.proxmox_node.home_assistant.disk_gb
    discard      = "on"
  }

  network_device {
    bridge      = "vmbr0"
    model       = "virtio"
    mac_address = "BC:24:11:21:C8:9F"
  }

  # Refuse any plan that would delete or replace this VM.
  lifecycle {
    prevent_destroy = true
  }
}
