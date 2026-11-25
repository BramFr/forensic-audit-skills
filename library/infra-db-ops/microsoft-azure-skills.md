# Microsoft Azure SDK & IaC Contract

Clean-room architectural contract for Azure SDK usage, managed-identity authentication, Bicep/ARM templates, and resilient service configuration.

## Core Design & Verification Matrix
#schema:area|standard_pattern|anti_pattern|verification
Identity|Use `DefaultAzureCredential` / Managed Identity (`azure-identity`)|Connection strings or static keys in source/env files|Inspect auth client init and RBAC least-privilege scope
IaC (Bicep)|Parameterized `.bicep` modules, explicit SKU/TLS >= 1.2, tags|Hardcoded subscription IDs or `publicNetworkAccess: Enabled`|Run `az bicep build` / `what-if` when `az` CLI is available
Resilience|Bounded timeouts, exponential backoff, idempotency keys|Infinite retries or swallowing `HttpResponseError` status|Check client retry options and transient status handling
Diagnostics|Structured logging without PII/tokens; correlation IDs|Dumping raw auth headers or SAS tokens to stdout|Verify log filters and secret redaction
