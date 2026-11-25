# UI/UX Pro Max Design System Contract

Clean-room contract for structured design-system synthesis (typography, palette tokens, spacing scale, accessibility contrast) and multi-breakpoint verification.

## LBYL Preconditions & Fallback
- **Optional CLI (`uipro`):** Check `shutil.which("uipro")` and `uipro --version` before invoking CLI generators; never download via `npx` at runtime.
- **Stdlib Fallback:** Inspect CSS/Tailwind/token files (`package.json`, `tailwind.config.*`, `:root` custom properties) directly and validate contrast/spacing ratios analytically.

## Design System Matrix
#schema:axis|requirement|threshold|verification
Color Tokens|Semantic roles (surface, ink, accent, border) with 60/30/10 balance|WCAG AA >= 4.5:1 text, >= 3:1 UI|Measure computed foreground/background luminance
Typography|Paired display + body font stack, tabular numerals for metrics|Line-height 1.4-1.6 body; max 2 families|Inspect font-family & computed scale steps
Layout Rhythm|Consistent 4px/8px grid, clear visual hierarchy, no cramped cards|Touch targets >= 44x44px; 0 horizontal overflow|Check 375px, 768px, 1440px viewports
Motion & State|Explicit hover, focus-visible, disabled, loading, empty, error states|`prefers-reduced-motion` respected|Verify focus ring and reduced-motion query

## Anti-Patterns to Reject
- Unconstrained rainbow gradients, low-contrast muted labels on tinted cards, missing focus outlines, and layout shift (`CLS > 0.1`) during async hydration.
