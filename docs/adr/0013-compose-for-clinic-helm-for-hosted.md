# 13. Compose for a clinic, Helm for hosted, Terraform for a cloud VM

Status: accepted

## Context
Most clinics have one server and no Kubernetes skills; billing firms and clinic groups may want hosting.

## Decision
Docker Compose with a one-command installer is the default. A Helm chart (one release per clinic) is installed on kind in CI. A Terraform module creates one encrypted VM with no inbound ports in the clinic's own AWS account; the region has no default because health-data residency decides it.

## Consequences
One image for all three. The same smoke test (seed, queue, report, audit chain) runs on Compose and on Kubernetes.
