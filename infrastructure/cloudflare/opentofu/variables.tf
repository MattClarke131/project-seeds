variable "cloudflare_api_token" {
  description = "Cloudflare API token scoped to the labmatt.com zone (Zone:DNS:Edit, Zone:Zone:Read)"
  type        = string
  sensitive   = true
}

variable "zone_name" {
  description = "Cloudflare zone to manage"
  type        = string
  default     = "labmatt.com"
}

variable "ingress_ip" {
  description = "Internal ingress-nginx LoadBalancer IP on the k8sVNet"
  type        = string
  default     = "10.0.10.2"
}

variable "gateway_ip" {
  description = "Internal Envoy Gateway LoadBalancer IP on the k8sVNet, replacing ingress_ip (#444)"
  type        = string
  default     = "10.0.10.62"
}

variable "gateway_hostnames" {
  description = "Subdomains already moved from ingress-nginx to the internal Envoy Gateway"
  type        = set(string)
  default = [
    "13ft",
    "agents",
    "anki",
    "audiobooks",
    "autobrr",
    "bazarr",
    "books",
    "chaptarr",
    "grafana",
    "headlamp",
    "jellyfin",
    "jellystat",
    "ladder",
    "ntfy",
    "prometheus",
    "prowlarr",
    "qbittorrent",
    "radarr",
    "radarr-portuguese",
    "sabnzbd",
    "sonarr",
    "sonarr-anime",
    "sonarr-portuguese",
    "todo",
    "vikunja",
  ]
}

variable "edge_proxy_ipv4" {
  description = "Public IPv4 of the Hetzner edge proxy (Pangolin tunnel), from infrastructure/tunnel/opentofu output public_ipv4"
  type        = string
}

variable "headscale_ipv4" {
  description = "Public IPv4 of the headscale server VPS"
  type        = string
  default     = "45.55.96.98" # reserved IP from infrastructure/headscale
}

variable "tailnet_assistant_ipv4" {
  description = "Tailscale IP of the Home Assistant VM (snakAssistant)"
  type        = string
  default     = "100.64.0.3"
}

variable "tunnel_hostnames" {
  description = "Subdomains routed through the Pangolin tunnel on the Hetzner edge proxy"
  type        = set(string)
  default = [
    "books-sync",
    "gimme",
    "mattflix",
    "pangolin",
    "pangolin-test",
  ]
}

variable "headscale_hostnames" {
  description = "Subdomains pointing at the headscale server VPS"
  type        = set(string)
  default = [
    "headscale",
  ]
}

variable "record_comments" {
  description = "Optional Cloudflare dashboard comment per hostname, for records that had one before import"
  type        = map(string)
  default = {
    headscale = "headscale server. running behind nginx on vps"
  }
}

variable "tailnet_assistant_hostnames" {
  description = "Subdomains pointing at the Home Assistant VM over Tailscale"
  type        = set(string)
  default = [
    "snakassistant",
  ]
}

variable "snakmox_ipv4" {
  description = "Tailscale IP of snakmox, the standalone Proxmox host (not part of the cluster in proxmox_nodes)"
  type        = string
  default     = "100.64.0.17"
}

variable "sleipnir_ipv4" {
  description = "Tailscale IP of sleipnir, the TrueNAS storage server"
  type        = string
  default     = "100.64.0.5"
}

variable "sleipnir_lan_ipv4" {
  description = "LAN IP of sleipnir, for clients that must not depend on Tailscale"
  type        = string
  default     = "10.0.10.20"
}

variable "proxmox_nodes" {
  description = "Proxmox VE cluster node hostnames mapped to their Tailscale IPs (for native ACME DNS-01 TLS)"
  type        = map(string)
  default = {
    nicholas = "100.64.0.18"
    livio    = "100.64.0.11"
    razlo    = "100.64.0.13"
  }
}
