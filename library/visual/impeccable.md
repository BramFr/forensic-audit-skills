# Impeccable Frontend Craft & Critique

Clean-room checklist for elevating frontend interfaces from generic scaffolding to intentional, accessible, high-clarity visual deliverables.

## Core Audit Lenses
#schema:lens|focus|failure_signal|remedy
Visual Hierarchy|Primary action and reading path stand out within 2 seconds|Competing bold weights, uniform card chrome|Establish 3 distinct size/weight tiers and generous whitespace
Color & Surface|Restrained palette, intentional elevation, crisp borders|Harsh pure-black/white glare or muddy gray-on-gray|Use tinted neutrals and hairline borders (`1px` subtle alpha)
Micro-Copy|Action-oriented labels, honest empty/error states|Vague "Something went wrong" or placeholder lorem|State cause, impact, and single recovery action
Interaction|Tactile feedback, keyboard navigation, zero dead controls|Clickable `<div>` without role, missing focus-visible|Use semantic `<button>`/`<a>` with clear `:focus-visible` ring
Resilience|Long strings, 0-item lists, 100+ items, narrow mobile|Truncated headers, overlapping badges, clipped modals|Apply `min-width: 0`, wrapping rules, and overflow containers

## Execution Workflow
1. Audit DOM structure and CSS tokens before editing.
2. Eliminate redundant wrappers, decorative clutter, and inconsistent spacing.
3. Verify keyboard Tab order, contrast ratios, and responsive breakpoints (`375px`, `1280px`) via browser inspection or computed-style check.
