# Vercel React & Next.js Engineering Rules

Clean-room contract covering React/Next.js rendering waterfalls, bundle size hygiene, Server/Client boundary discipline, and Web Interface checks.

## High-Impact Optimization Rules
#schema:domain|rule|anti_pattern|check
Async Waterfalls|Start independent fetches in parallel (`Promise.all`) or stream with Suspense|Sequential `await a; await b;` in Server Components|Inspect async chains in route handlers and pages
Bundle Size|Import direct modules; lazy-load heavy charts/editors via `next/dynamic`|Barrel re-exports pulling entire icon/utility packs|Check client bundle chunks and `"use client"` boundary
RSC Boundary|Keep secrets, DB queries, and heavy parsing in Server Components|Marking top-level layouts `"use client"` unnecessarily|Grep `"use client"` directives and serializable props
Re-renders|Derive state during render; stabilize callbacks/context values|Syncing props into `useState` via `useEffect`|Review `useEffect` chains and unstable object literals
Web UI|Semantic landmarks, visible labels, `alt` text, `font-display: swap`|Div soup, missing form `<label>`, layout-shifting images|Verify DOM landmarks and image `width`/`height`

## Workflow
1. Profile data-fetching topology (`layout` -> `page` -> leaf) before refactoring components.
2. Push `"use client"` leaves as deep as possible; pass minimal serializable props across the boundary.
3. Re-measure build output or route timings after edits (`state_before != state_after`).
