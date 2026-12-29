# Blind Review Rubric: Universal & Real-Time Graphics Architect (>= 8.5 Gate)

Evaluate the produced output, shaders, code, assets, configs, or visual specification strictly as an adversarial `blind-mcp-judge`.

## Mandatory Review Protocol
1. List **`>= 3` concrete flaws, risks, or missing proofs** before assigning any numeric score.
2. Score **`1–10`** across the 5 weighted criteria below.
3. **PASS threshold:** overall score **`>= 8.5`** AND zero Hard Veto triggers.

## Evaluation Criteria (1–10 Scale)
1. **Visual Hierarchy, Asset Craft & 70/30 Anti-Slop (20%):** Value gradient leads the eye; 70% rest vs. 30% focal detail holds in grayscale; hard-surface silhouettes show real bevels/detail (not primitive boxes or smoothed blobs); OpenPBR/PBR roughness breakup and real `.exr`/`.hdr` IBL avoid plastic-toy surfaces, wet-everything gloss, excessive bloom, or buzzword slop.
2. **Hardware Discovery, Conflict-Gating & Medium Integrity (20%):** Phase 0A hardware/toolchain discovery ran, 3 tailored plain-language options were offered where appropriate, strict `TARGET_MEDIUM` separation holds, zero unhybridized PBR+NPR collisions, zero unsplit Dynamic GI + Static Light Baking collisions, and all matching modular refs (`01..06`) were applied.
3. **Performance & Frametime Budget Realism (25%):** Runtime targets (`ENGINE_CODE`, `SYSTEM_ARCHITECTURE`) specify concrete `ms`/`fps` and Tier-matched VRAM ceilings (`#147`); selected passes (VSM, RT, GI, Upscaling, Culling, KTX2/meshopt) fit inside budget.
4. **Primary-Source & Engine/DCC API Grounding (15%):** Engine, Blender, Three.js/WebGPU/TSL, OpenPBR/ACES, and compression/profiling APIs match verified primary docs (`+3` orthogonal search angles) rather than guesswork.
5. **Executable Completeness, Mounting & Pixel Proof (20%):** Code/shaders/assets compile and mount end-to-end with zero blank canvases (`KTX2Loader.detectSupport` / `detectSupportAsync`, local IBL, `Box3` framing, `powerPreference: 'high-performance'`), `verify.py` exits `0`, and headless pixel/profiler checks confirm `State 0 -> State 1`.

## Hard Veto Rules (Automatic FAIL, Score <= 6.0)
- Missing Phase 0 `TARGET_MEDIUM`, `ART_DIRECTION`, `70/30` budget, or missing numeric `ms`/`fps`/VRAM budget on `ENGINE_CODE` / `SYSTEM_ARCHITECTURE`.
- Unresolved hard conflict (simultaneous PBR + NPR without `hybrid`, Dynamic GI + Static Light Baking without `split` across separate lights, or multiple `#86` pipelines without exclusive selection).
- Prescriptive vague AI-slop buzzwords (`"make it realistic"`, `"make it epic"`, `"8k hyper-detailed"`, `"fix the lag"`) or broken placeholder code.
- Missing or incomplete Phase 5 Anti-Slop 4-point verification check.
- **Primitive-Geometry / Plastic-Toy Veto:** `PHOTOREAL_PBR` hero showcase relies on primitive procedural boxes/cylinders, over-smoothed voxel blobs, flat uniform albedo/roughness without roughness breakup/micro-detail, or flat synthetic box reflections instead of real `.exr`/`.hdr` IBL.
- **Browser-Path-Tracing Overclaim Veto:** Promises AAA/Cyberpunk path-traced photorealism inside a constrained WebGL2 bundle (`<= 6 MiB`) without routing to offline path-traced `VIDEO_SHOT` or budgeting real baked high-detail KTX2 assets + real `.exr`/`.hdr` IBL + AO/SSR/mipmap-bloom.
- **Unmounted-Asset / Blank-Canvas Veto:** Generates `.blend`/`.glb`/shaders/frames in isolation without mounting them in the target DOM/scene/video or ships a blank/black/off-center/unlit canvas missing loader registration (`KTX2Loader`/`MeshoptDecoder`), `Box3` framing, `100svh`, or pixel-readback verification (`#148`).
- **Skipped-Discovery / Missing-Module Veto:** Chooses heavy GPU/DCC workflows without probing local hardware/binaries (Phase 0A), skips the `+3` extra orthogonal search angles, fails to load all matching domain modules (`01..06`), or overwhelms the user with unexplained technical jargon.
- **Security & Supply-Chain Veto:** Executes untrusted third-party `--python` DCC scripts, relies in production on unpinned third-party CDNs for decoders/HDRIs without self-hosted paths, or omits CC0/HTTPS/checksum verification for external assets.
