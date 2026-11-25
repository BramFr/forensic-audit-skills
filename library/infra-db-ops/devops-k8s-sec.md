# DevOps, Kubernetes & IaC Security Contract

Clean-room contract for hardening containers, Kubernetes manifests, Terraform/IaC modules, and CI/CD pipelines.

## LBYL Preconditions & Fallback
- **Optional Scanners:** Check `kubectl version --client`, `trivy --version`, `checkov --version`, or `hadolint --version` locally before running; fall back to direct YAML/HCL/Dockerfile AST/text inspection.

## Hardening Checklist
#schema:layer|hardening_invariant|risk_prevented|verification
Container|Multi-stage build, non-root `USER`, pinned base digest, `.dockerignore`|Root escape, bloated attack surface, secret leak in layers|Inspect `FROM`, `USER`, `COPY` in `Dockerfile`
Kubernetes|`runAsNonRoot: true`, `allowPrivilegeEscalation: false`, `readOnlyRootFilesystem: true`, `resources` limits|Privilege escalation, noisy-neighbor DoS|Check `securityContext` and `NetworkPolicy` in manifests
Terraform|Remote encrypted state, least-privilege IAM, no `0.0.0.0/0` ingress|State secret exposure, overly permissive blast radius|Run `terraform validate` / `plan` before apply
CI/CD|Pin GitHub Actions to full 40-char commit SHA; minimal `permissions:`|Supply-chain tag hijacking, `GITHUB_TOKEN` escalation|Audit `.github/workflows/*.yml` `uses:` and `permissions:`
