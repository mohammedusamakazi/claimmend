variable "name" {
  description = "Name prefix for every resource (one install per clinic)."
  type        = string
  default     = "claimmend"
}

variable "region" {
  description = "AWS region. No default on purpose: choose one that meets the clinic's data-residency rules for health data."
  type        = string
}

variable "instance_type" {
  description = "CPU-only default (about two minutes per narrative note with qwen3:8b). Use g6.xlarge for a GPU."
  type        = string
  default     = "m7i.2xlarge"
}

variable "disk_gb" {
  description = "Encrypted root volume size: OS, Docker images, the model, the database and notes."
  type        = number
  default     = 80
}

variable "repo_url" {
  description = "Git URL of this repository."
  type        = string
  default     = "https://github.com/mohammedusamakazi/claimmend.git"
}

variable "repo_ref" {
  description = "Tag or commit to install. Pin a release tag in production."
  type        = string
  default     = "main"
}

variable "env_ssm_parameter" {
  description = "Name of a SecureString SSM parameter holding the .env file. Create it before apply."
  type        = string
  default     = "/claimmend/env"
}

variable "tags" {
  type    = map(string)
  default = {}
}
