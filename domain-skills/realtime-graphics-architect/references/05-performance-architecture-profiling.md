# Domain G: Performance, Render Graphs, Compression, VRAM & Verification

### Core (37–42)
37. **Frustum & Occlusion Culling:** Skip rendering objects outside the camera frustum or behind verified occluders before draw submission.
38. **GPU Instancing & Draw Call Batching:** Merge identical meshes (foliage, rocks, props, modular kits) into instanced or indirect draw calls.
39. **LOD, Geometry Clipmaps & Billboard Impostors:** Step down triangle density by screen coverage, use concentric terrain clipmaps, and swap distant props to octahedral/billboard impostors.
40. **Object Pooling:** Pre-allocate and recycle projectiles, decals, audio voices, and VFX nodes to eliminate runtime GC and allocator hitches.
41. **Mesh Quantization, Trim Sheets & Tree Shaking:** Pack vertex attributes into 16-bit normalized formats, share trim sheets across architectural kits, and strip unused engine modules/shaders on export.
42. **Procedural Generation & Wave Function Collapse (WFC):** Synthesize roads, interiors, and biome layouts from compact seeds and adjacency constraints.

### Modern Production & GPU Extensions (85–98)
85. **Render Graph / Frame Graph Architecture:** Declaratively model pass dependencies, transient render-target aliasing, and automatic barriers; slashes VRAM footprint and prevents sync bugs.
86. **Clustered Forward+ vs. Deferred / Visibility Buffer Shading:** Separate light binning (`Clustered Forward+` for MSAA/transparency) from surface shading (`G-buffer Deferred` vs. `Visibility Buffer` storing primitive/material IDs to cut quad overdraw); select ONE exclusive shading architecture per project.
87. **GPU-Driven Rendering (`MultiDrawIndirect`) & Meshlets / Mesh Shaders (`meshoptimizer`):** Cull instances and 64-triangle meshlets on GPU before rasterization; bypasses CPU draw-call bottlenecks at higher shader complexity.
88. **Hierarchical Z-Buffer (`Hi-Z` / `HZB`) Occlusion Culling & Early-Z Depth Pre-Pass:** Test bounds against a mip-pyramid of depth; eliminates occluded draws and fragment overdraw.
89. **Reversed-Z Floating-Point Depth Buffer:** Map near=`1.0` and far=`0.0` in `D32_SFLOAT` (`GREATER_OR_EQUAL`, `[0,1]` clip) to eliminate distant Z-fighting; note 64-bit `D32_SFLOAT_S8_UINT` bandwidth vs. `D24S8`.
90. **Bindless Textures & Descriptor Indexing:** Index global texture/buffer arrays directly via draw/material IDs in shaders; eliminates descriptor-set rebinds for single-call Visibility/Indirect shading.
91. **Pipeline State Object (`PSO`) Precaching & Shader Permutation Pruning:** Compile PSOs ahead of gameplay and strip unused `#ifdef` variants to prevent compilation stutter and shrink builds.
92. **GPU Block Compression (`BC7`, `ASTC`, `KTX2` / `Basis Universal` `UASTC` / `XUASTC` / `XUBC7` / `RDO`) & Mipmap Streaming:** Store textures in native GPU block formats rather than uncompressed PNG/RGBA8; cuts VRAM 4x–8x and halves texture bandwidth.
93. **Virtual Texturing (SVT / RVT) & Texture Arrays / UDIM Atlases:** Stream visible 128x128 mip tiles into a fixed physical cache and pack terrain splats into RVT inside strict VRAM ceilings.
94. **Variable Rate Shading (`VRS`) & `FP16` / `mediump` Shader Math:** Shade peripheral/blurred regions at 2x2 coarse pixels and pack non-position math in `FP16`/`mediump` when ALU-bound (verify via profiler).
95. **Quad Overdraw Mitigation, Sub-Pixel Culling & Vertex Cache/Fetch Optimization:** Cull sub-pixel micro-triangles via LOD/meshlets and reorder index buffers (`meshoptimizer`) to prevent wasted 2x2 quad ALU work.
96. **Async Compute & Wave/Warp Occupancy Tuning:** Overlap culling, SSR, and particle compute passes with shadow/depth graphics queues while tuning VGPR usage at careful barrier-sync cost.
97. **Data-Oriented Design (`ECS` / `SoA`) & Multithreaded Command-Buffer Recording:** Pack hot arrays sequentially in cache lines (`SoA`) and record draw lists across worker threads for linear CPU scaling.
98. **Hardware GPU/CPU Profiling (`RenderDoc`, `Tracy`, `Nsight`, `AMD RGP`, `PIX`, `Intel GPA`):** Measure exact pass timings, stall reasons, bandwidth saturation, and occupancy on target hardware before and after every optimization.

### Next-Gen Budgets & Automated Visual Proof (147–148)
147. **Hardware-Tier VRAM & Draw-Call Budget Matrix:** Lock explicit ceilings per target tier (`Tier 0`..`Tier 4`; map `@pmndrs/detect-gpu` `0..3` -> `Tier 0..3`, upgrade to `Tier 4` only via WebGPU `adapter.limits` / RT probe, with `adapter.limits`/frametime overrides for 2026+ GPUs post-Dec-2025 `gfxbench.com` freeze):
    - **Tier 0 (No WebGL2 / `< 15 fps` Fallback):** Static hero poster or keyframe-scrubbed `<video>`/`WebCodecs` fallback (`<= 3 MB` total transfer).
    - **Tier 1 (Mobile Web / Low-Power iGPU):** `<= 150 MB` VRAM, `<= 100k` tris, `<= 60` draw calls, `<= 1024 px` textures, `<= 3 MB` gzipped GLB, `30–60 FPS`.
    - **Tier 2 (Shared-VRAM iGPU / 4 GB Entry dGPU Laptop):** `<= 1.2 GB` VRAM, `<= 500k` tris, `<= 250` draw calls, `1K–2K` KTX2 textures, `16.6 ms` @ 60 FPS.
    - **Tier 3 (8–12 GB Mid-Range Desktop):** `<= 5 GB` VRAM, `<= 2M` tris, `<= 1,500` draw calls, `2K–4K` BC7/KTX2, `8.3–16.6 ms`.
    - **Tier 4 (16–24 GB High-End RT / Workstation):** `<= 12 GB` VRAM, GPU-driven Nanite/RT enabled, `4K` textures + Cycles/MRQ offline option.
148. **Automated Headless Pixel-Readback & Luminance/Variance Non-Blank Gate:** Capture rendered `<canvas>`/viewport buffers in headless Playwright (`--use-gl=angle` / WebGPU) or headless engine CLI and verify: non-zero RGB variance (`stddev > 2.0` on `0–255` 8-bit sRGB channels, or `> 0.008` in `0..1` normalized sRGB, not linear light), histogram guard rejecting shader-error magenta (`#FF00FF`), `NaN` blocks, or single-hue dominance, non-black IBL reflections, `0` console/WebGL/WGSL errors, and `state_before != state_after` across scroll/camera states.
