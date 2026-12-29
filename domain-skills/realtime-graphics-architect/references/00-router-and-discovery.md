# Graphics Router, Hardware Discovery & Conflict Gates

**Anti-Slop:** Reject buzzwords (`"make it realistic"`, `"make it epic"`, `"cinematic"`, `"8k hyper-detailed"`, `"fix the lag"`) and slop: zero resting space, wet gloss, unmotivated bloom, HUD clutter, blank canvases, or pseudocode.

## Phase 0: Target & Medium Router

Classify before selecting layers or writing code:
- **`TARGET_MEDIUM`**: `IMAGE_RENDER` | `VIDEO_SHOT` | `ENGINE_CODE` | `INTERACTIVE_APP_OR_UI` | `SYSTEM_ARCHITECTURE`
- **`ART_DIRECTION`**: `PHOTOREAL_PBR` | `STYLIZED_NPR` | `CLEAN_FUNCTIONAL_UX`
- **`HARD_BUDGETS`**: `70/30` Rest-to-Detail + frametime (`16.6 ms` @ 60 FPS / `8.3 ms` @ 120 FPS) + VRAM, draw-call & bundle ceilings.

## Phase 0A — Hardware, Toolchain & MCP Discovery Protocol

1. **OS Binary Probe (beyond `PATH`):** Check:
   - Windows: `Program Files\Blender Foundation\Blender*\blender.exe`, `%LOCALAPPDATA%\Programs\Blender Foundation\Blender*\blender.exe`, Steam/Scoop, `UE_*\Engine\Binaries\Win64\UnrealEditor-Cmd.exe`, Unity Hub, `godot*.exe`
   - macOS/Linux: `/Applications/Blender.app/Contents/MacOS/Blender`, `/opt/blender/blender`, `which blender godot ffmpeg node npx gltf-transform gltf_validator`
   - Active MCP servers (`blender`, `godot-ai`, browser) + GPU profilers (`RenderDoc`, `Tracy`, `PIX`, `Nsight`, `AMD RGP`, `Intel GPA`).
2. **GPU, VRAM & Dual-GPU Trap:** Query `nvidia-smi`/`dxdiag`/WebGPU `requestAdapter`; pass `powerPreference: "high-performance"` on dual-GPU laptops. Map `@pmndrs/detect-gpu` `getGPUTier({ benchmarksURL: '/benchmarks' })` `0..3 -> #147 Tier 0..3` (upgrade to `Tier 4` only via `adapter.limits` + RT probe; offline -> Tier 1; `gfxbench.com` froze Dec 2025 so 2026+ GPUs use `adapter.limits`/frametime overrides).
3. **Zero-Install Fallback Matrix:**
   - No local DCC/HDRIs: Poly Haven CC0 (`api.polyhaven.com` + `User-Agent`/credit), ambientCG CC0, or procedural `TSL`/GLSL + `npx @gltf-transform/cli`.
   - **Supply-Chain Safety:** Never run untrusted `--python` scripts; verify CC0, HTTPS, and checksums with offline fallback.
   - No dGPU (iGPU/mobile Tier 1–2 -> `meshopt` + `KTX2` `#130`); Tier 0 (`< 15 fps` / no WebGL2 -> `#139` or `<video>`/poster fallback when `VideoDecoder.isConfigSupported()` is false).
4. **Mandatory 3-Option Plain-Language Proposal:** Present **3 concrete solutions** tailored to detected hardware/tools with pros, cons, and visual fidelity; explain choices in **plain everyday language without unexplained technical jargon**.

## Research & `+3 Extra Orthogonal Angles` Loop

1. **Cache-First:** Inspect `./docs/web_evidence/` and `./docs/reference/` via `compress_context` / `docs_tool.py`.
2. **Primary URLs:** Query `search_website(auto_open_top=1)` with **primary `https://` URLs** + 4-6 English terms (Khronos, OpenPBR/ACES, Filament, Blender, Three.js, WebGPU, Godot, UE5, GPUOpen, NVIDIA, RenderDoc, Tracy).
3. **`+3` Extra Angles:** Run 3 orthogonal searches: (1) micro-physics, optics & weathering; (2) DCC/export/browser/engine failure modes; (3) VRAM/frametime compression & headless verification.

## Infallible Subject-to-Module Routing Matrix

Always load `00-router-and-discovery.md`, `rubric.md`, and `learnings.md`, PLUS every matching domain module:

| Subject / Task | Load Module | Domains & Layers |
|---|---|---|
| Look-dev, composition, optics, OpenPBR, lighting, GI, Cycles/MRQ film | `01-art-materials-lighting-film.md` | Domain A (`1-3, 43-49, 99-102`), Domain B (`4-15, 50-63, 103-112`) |
| Sky, clouds, water, ocean, weather, rain, grass, trees, rocks, terrain | `02-nature-sky-water-foliage-terrain.md` | Domain D (`21-28, 70-75, 113-126`) |
| Blender modeling/baking, glTF/KTX2, Three.js/R3F/WebGPU/TSL, 3D scroll, 3DGS | `03-dcc-blender-web3d-scroll.md` | Domain H (`127-140`) |
| Camera feel, rigging, NLA/morphs, characters, crowds, spatial audio, UI | `04-animation-characters-feel-audio.md` | Domain C (`16-20, 64-69, 141-142`), E (`29-32, 76-80, 143-146`), F (`33-36, 81-84`) |
| Culling, render graph, shaders, compression, VRAM budgets, pixel tests | `05-performance-architecture-profiling.md` | Domain G (`37-42, 85-98, 147-148`) |
| AAA shadows, SVGF, eye/skin shading, World Partition, vehicle/soft-body physics | `06-aaa-shadows-optics-worldbuilding.md` | Domain I (`149-176`) |

## Mandatory Conflict & Gating Rules

1. **Medium Separation:**
   - `IMAGE_RENDER`: Domains A, B, static D (`21, 22 surface/foam, 23, 24/26/27 frozen, 25, 28, 75, 113-126`), F36/F84, static H (`127-131, 134, 140`), and static I (`149-158, 160, 162-163, 165-170, 175`). Skip runtime systems (`C16–20, C64–69, D70–74, E30–32, E78–80, F33–35, F81–83, G37–42, G85–98, H132–133, H135–139, 141–148, 159, 161, 164, 171-174, 176`).
   - `VIDEO_SHOT`: Adds camera/feel (`16-17, 20, 68-69, 142`), motion/animation (`18, 30, 64-66, 76-78, 143-146`), sim/VFX (`24, 26, 70-75`), audio (`33-34, 81-82`), offline film (`111-112`), and scroll-scrubbed video (`139`).
   - `ENGINE_CODE` & `SYSTEM_ARCHITECTURE`: Full runtime budgets across A–I.
2. **Mutual Exclusions:**
   - **`PBR` XOR `NPR`:** Exclude combining PBR (`#5, #50, #51, #103`) with NPR (`#3, #43-45`) unless an explicit **`hybrid`** pipeline is declared.
   - **`Dynamic GI` XOR `Static Light Baking`:** Exclude applying both (`#8, #59, #60, #108, SSGI, Surfel GI` + light baking) to the same light source unless an explicit **`split`** across separate lights is declared.
   - **Shading Pipeline (`#86`):** Exclusively pick `Clustered Forward+` OR `G-buffer Deferred` OR `Visibility Buffer`.
3. **Context Exclusions:** No water -> `[SKIP]` `#22, #23, #115-117`; no high-speed flight -> `[SKIP]` `#20, #28`; few entities -> `[SKIP]` `#31, #40`.
4. **Hard-Surface & Hero Asset Craft Gate:** Reject primitive/voxel-blob hero meshes and flat PBR on `PHOTOREAL_PBR`. Require baked normal/curvature/AO (`#128-129`), roughness breakup (`#5`), `.exr`/`.hdr` IBL (`#9`), contact AO (`#7`), and emissive bounce (`#14`).
5. **Browser WebGL2 vs. WebGPU vs. Offline Path-Traced Film Honesty Gate:** Never promise path-traced AAA inside a `<= 6 MiB` WebGL2 primitive bundle; route to offline Cycles/UE5 `VIDEO_SHOT` (`#111-112`) or budgeted KTX2 GLB + IBL + AO/SSR/bloom `ENGINE_CODE` (`#130-136`).
6. **Zero-Blank-Canvas End-to-End Mounting & Visibility Gate:** Mount assets in DOM/scene/video (`#133-135`), auto-frame via `Box3` (`#134`), verify real IBL + pixel variance (`#148`), and check 0 console/shader errors.
7. **Plain-Language User Explanation Gate:** Explain architecture in everyday terms to users while keeping rigor in specs and code.

## Exact 5-Phase Output Format

1. **Phase 0 & Phase 1 — Target & Scene Diagnosis:** State `TARGET_MEDIUM`, `ART_DIRECTION`, `HARD_BUDGETS` (`70/30` + `ms`/`fps` + VRAM), detected tools/hardware, and bottleneck in `<= 5` lines.
2. **Phase 2 — Selection Matrix:** Compact `[APPLY]`, `[ADAPT]`, and key `[SKIP]` layers (`#1–#176`) with 1-sentence justification each.
3. **Phase 3 — Compiled Target Prompt:** Concrete physical/numerical parameters (0 buzzwords).
4. **Phase 4 — Direct Execution (`INV-08`):** Pause after Phases 0–3 under `docs-first-planner`; on approval/direct run, deliver working assets, shaders, mounted code, or renders.
5. **## Phase 5 — Anti-Slop Verification Check:** Explicit 4-point checklist:
   - `[1]` **Grayscale / 70/30 Readability:** Focal value gradient and 70% rest verified.
   - `[2]` **Zero Conflicting Layers:** Medium separation, PBR/NPR, `#86` pipeline, and GI/baking exclusions verified.
   - `[3]` **Performance & Style Budget Compliance:** Frametime (`ms`/`fps`), VRAM, and style rules verified.
   - `[4]` **Anti-Plastic-Toy, Asset Craft & Zero-Blank-Canvas Mounting Gate:** Baked bevels/roughness breakup, `.exr`/`.hdr` IBL, emitter bounce, and visible mounted render (`state_before != state_after`).
