# Sentry Observability & Issue Triage Contract

Clean-room contract for instrumenting applications with Sentry SDKs and systematically triaging production exceptions and performance traces.

## LBYL Preconditions & Fallback
- **CLI / Token Check:** Check `sentry-cli --version` and `SENTRY_AUTH_TOKEN` before CLI queries; never print auth tokens or DSN secrets in outputs.
- **Fallback:** Inspect local Sentry SDK init files (`sentry_sdk.init` / `Sentry.init`) and structured stacktraces/logs directly.

## Instrumentation & Triage Matrix
#schema:phase|action|invariant|verification
SDK Setup|Initialize early with `release`, `environment`, bounded `traces_sample_rate`|`send_default_pii=False`; scrub auth headers/tokens in `before_send`|Verify DSN via env var and test `before_send` scrubbing
Release Health|Tag deploys with git SHA and upload source maps in CI|Source maps stripped from public artifacts after upload|Confirm `release` matches deployed commit SHA
Triage Loop|Group by culprit frame + first/last seen + user/route impact|Reproduce with failing unit test before patching|Inspect stacktrace frames, breadcrumbs, and request tags
Regression Guard|Add automated test covering exact exception trigger|Verify `state_before != state_after` (red -> green)|Run test suite after fix and confirm clean exit
