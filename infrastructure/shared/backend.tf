terraform {
  backend "s3" {
    bucket       = "labmatt-tofu-state"
    key          = "${local.state_name}/terraform.tfstate"
    region       = "auto"
    use_lockfile = true

    # R2 has no STS, IAM or EC2 metadata API, and rejects AWS region names.
    skip_credentials_validation = true
    skip_requesting_account_id  = true
    skip_metadata_api_check     = true
    skip_region_validation      = true
    skip_s3_checksum            = true
  }
}
