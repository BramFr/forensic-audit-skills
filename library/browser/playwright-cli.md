# Playwright CLI Session Contract

Clean-room operational guide for driving browser sessions, viewport checks, screenshots, and traces via `playwright-cli` / Playwright CLI.

## LBYL Preconditions & Fallback
- **Binary Check:** Check `playwright-cli --version` (or `playwright --version`) before issuing session commands; never trigger implicit `npx` downloads.
- **Fallback:** If unavailable, fall back to existing workspace Playwright test runner (`pytest` / `playwright test`) if configured, or report `Browser_CLI` unavailable.

## Session & Verification Commands
#schema:action|pattern|output_control|verification
Open Session|`playwright-cli open <url> --viewport-size=1440,900`|Bound session name if parallel|Check HTTP status & zero uncaught page errors
Inspect DOM|`playwright-cli snapshot`|Keep compact ref map only|Verify expected landmarks and interactive roles
Capture View|`playwright-cli screenshot --filename=shot.png`|Write PNG to workspace/temp path|Check PNG exists, non-zero bytes, dimensions match
Mobile Check|`playwright-cli resize 375 812` + `screenshot`|Verify responsive layout|Confirm zero horizontal scroll overflow
Cleanup|`playwright-cli close`|Release browser process|Verify exit 0 and no orphan sessions
