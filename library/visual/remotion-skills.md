# Remotion Programmatic Video Contract

Clean-room contract for deterministic React-based video compositions, frame-accurate timing, asset preloading, and render verification.

## LBYL Preconditions & Fallback
- **CLI Check:** Verify `node --version` and local `node_modules/.bin/remotion --version` (only if installed in workspace; never invoke `npx` downloads).
- **Stdlib Fallback:** Audit `remotion.config.*`, `<Composition>` definitions, frame math, and asset paths statically via `compress_context`.

## Composition Invariants
#schema:area|rule|threshold|check
Determinism|Drive all motion from `useCurrentFrame()` and `fps` (`interpolate`/`spring`)|Zero `Math.random()` without `random(seed)` or `CSS transition`|Search for CSS animations, unseeded random, `Date.now()`
Sizing & FPS|Explicit `width`, `height`, `fps`, `durationInFrames` on `<Composition>`|Standard 1920x1080 or 1080x1920, integer frames|Validate `Root.tsx` composition props
Assets|Load local media via `staticFile()` and wrap `<Img>`/`<Video>` safely|No broken relative paths or unawaited network fonts|Verify referenced files exist under `public/`
Pacing|Clamp `interpolate(..., { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' })`|Zero overshoot glitches or negative opacity/scale|Inspect `interpolate` calls for explicit clamping
Render Gate|Render single still frame before full encode (`remotion still`)|Frame 0 and midpoint frame visually verified|Inspect output PNG dimensions and non-blank content
