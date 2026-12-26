variable "state_passphrase" {
  description = "Encrypts state and plans. Set by tofu.sh"
  type        = string
  sensitive   = true
}

terraform {
  backend "s3" {
    # Must be unique per root: two roots sharing a bucket would destroy each other's resources.
    bucket       = "labmatt-tofu-gung-ho-guns"
    key          = "terraform.tfstate"
    region       = "auto"
    use_lockfile = true

    # R2 has no STS, IAM or EC2 metadata API, and rejects AWS region names.
    skip_credentials_validation = true
    skip_requesting_account_id  = true
    skip_metadata_api_check     = true
    skip_region_validation      = true
    skip_s3_checksum            = true
  }

  encryption {
    key_provider "pbkdf2" "main" {
      passphrase = var.state_passphrase
    }
    method "aes_gcm" "main" {
      keys = key_provider.pbkdf2.main
    }
    state {
      method   = method.aes_gcm.main
      enforced = true
    }
    plan {
      method   = method.aes_gcm.main
      enforced = true
    }
  }
}
