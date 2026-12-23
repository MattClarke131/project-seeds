variable "proxmox_host" {
  description = "Proxmox API endpoint"
  type        = string
}

variable "proxmox_token_id" {
  description = "Proxmox API token ID (format: user@pve!token-name)"
  type        = string
}

variable "proxmox_token_secret" {
  description = "Proxmox API token secret"
  type        = string
  sensitive   = true
}

variable "ssh_public_key" {
  description = "Public key allowed to log in to containers as root (~/.ssh/keys/snaknet.pub)"
  type        = string
}

variable "lan_gateway" {
  description = "Router address on the LAN"
  type        = string
  default     = "192.168.0.1"
}

variable "debian_template" {
  description = "Debian container template, already downloaded to the node"
  type        = string
  default     = "local:vztmpl/debian-12-standard_12.12-1_amd64.tar.zst"
}

variable "proxmox_node" {
  description = "Proxmox node configuration"
  type = object({
    name             = string
    host_ip          = string
    memory_mb        = number
    host_reserved_mb = number

    home_assistant = object({
      ip_address = string
      cores      = number
      memory_mb  = number
      disk_gb    = number
    })

    adguard = object({
      ip_address = string
      memory_mb  = number
      disk_gb    = number
    })
  })

  validation {
    condition = (
      var.proxmox_node.home_assistant.memory_mb
      + var.proxmox_node.adguard.memory_mb
      + var.proxmox_node.host_reserved_mb
    ) <= var.proxmox_node.memory_mb
    error_message = "Guest memory + host_reserved_mb exceeds total host memory."
  }

  default = {
    name             = "snakmox"
    host_ip          = "100.64.0.17"
    memory_mb        = 15909
    host_reserved_mb = 4096

    home_assistant = {
      ip_address = "192.168.0.15"
      cores      = 2
      memory_mb  = 8192
      disk_gb    = 32
    }

    adguard = {
      ip_address = "192.168.0.53"
      memory_mb  = 1024
      disk_gb    = 32
    }
  }
}

variable "vm_id" {
  description = "VM ID for the Home Assistant VM"
  type        = number
  default     = 100
}
