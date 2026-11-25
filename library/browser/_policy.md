# Browser CLI Library Policy
- **Gate:** Activate for live DOM inspection, screenshot capture, or E2E browser workflows (`Browser_CLI`).
- **LBYL Precondition:** Always verify the CLI binary (`agent-browser --version` or `playwright-cli --version` / `playwright --version`) before calling; fall back to Python stdlib HTTP/HTML inspection or report missing prerequisite honestly.
- **Stdout & Hygiene:** Redirect verbose DOM snapshots to temp files or filter to targeted selectors; close browser sessions cleanly after checks.
