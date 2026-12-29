# AWS VM module

One encrypted EC2 instance in the clinic's own AWS account, for clinics without a suitable server.
No inbound ports, SSM for admin access, daily EBS snapshots kept 14 days. The local model runs on
the instance; there is no cloud model permission. The region has no default: pick one that meets the
clinic's data-residency rules for health data.

```bash
aws ssm put-parameter --name /claimmend/env --type SecureString --value file://.env
terraform init && terraform apply -var region=<region> -var repo_ref=v0.1.0
```

The instance must reach the HIS: over the clinic's VPN for a FHIR endpoint, or through a shared
folder for file exports. `terraform validate` runs in CI; an `apply` needs an AWS account and is not
part of CI.
