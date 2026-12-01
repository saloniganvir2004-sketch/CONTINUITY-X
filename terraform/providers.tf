provider "aws" {
  region = var.aws_region

  default_tags {
    tags = local.common_tags
  }
}

provider "aws" {
  alias  = "dr_secondary"
  region = var.dr_secondary_region

  default_tags {
    tags = merge(local.common_tags, {
      Role = "disaster-recovery-secondary"
    })
  }
}
