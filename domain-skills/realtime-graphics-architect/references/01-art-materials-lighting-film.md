# Domain A & B: Look-Dev, OpenPBR, AAA Lighting & Offline Film

## Domain A — Art Direction, Readability, Camera Optics & Style

### Core (1–3)
1. **Value Gradient & 70/30 Areas of Rest:** Dark-to-light focal gradient; 70% low-saturation rest vs. 30% detail; albedo in `0.04–0.85` sRGB (off `#000000`/`#FFFFFF`).
2. **Silhouette & Edge Control:** Grazing Fresnel Rim Light, or Inverse Hull Outlines using smoothed secondary vertex normals in the tangent channel.
3. **Stylized / NPR Shaders (Alternative to PBR):** Anisotropic Kuwahara painterly pass, or directed vertex normals with ILM / Stepped Light Ramps for cel-shading.

### Modern Production & GPU Extensions (43–49)
43. **Sobel / Roberts Cross Depth-Normal Edge Detection:** Screen-space depth + view-normal outlines (`~0.2 ms`), sensitive to noisy normals.
44. **Tonal Art Maps (TAM) & Procedural Cross-Hatching:** Mip-mapped luminance hatching preserving ink density across distance.
45. **MatCap & Stylized Specular Lobes:** View-space sphere-map + clamped/stepped highlights (~0 ALU), incompatible with dynamic multi-light PBR.
46. **Luminance Desaturation & Aerial Value Compression:** Distance-driven contrast compression + sky-hue shift at negligible fragment cost.
47. **Halftone / Ordered Bayer Dithering:** Screen/UV threshold matrices for retro print & dithered LOD fades; zero sort overhead vs. pattern grain.
48. **Key/Fill Color-Temperature Separation:** Warm key (`3200–5500 K`) vs. cool sky/bounce fill (`7500–12000 K`) at 0 GPU cost.
49. **3D LUT Color Grading & EV100 Auto-Exposure:** Log tetrahedral LUT + clamped EV100 histogram curbing highlight blowout (`~0.2 ms`).

### Next-Gen Optics & Auditing (99–102)
99. **Blue-Noise Sky & Gradient Dithering:** Triangular blue-noise (`+-1 LSB`) pre-quantization removing 8/10-bit Mach banding at 1 tap.
100. **Physical Cine-Camera Diaphragm Blade Bokeh & F-Stop DoF:** 5–9 blades, focal distance, `24x36 mm` sensor at f/1.4–f/5.6; circular fallback on low tiers.
101. **Restrained Physical Lens Optics:** Subtle barrel/anamorphic squeeze, edge CA (`<= 1.5 px`), cos4 vignette; zero muddy lens-dirt overlays.
102. **False-Color Luminance & Perceptual Glare Auditing:** Inspect 16.5-stop `AgX` / `False Color` (`-10..+6.5 EV`) before look lock.

## Domain B — Surfaces, OpenPBR Materials, AAA Lighting, GI & Offline Film

### Core (4–15)
4. **Procedural Noise:** Multi-scale Perlin, fBm, and Voronoi noise breaking tiling on terrain and large surfaces.
5. **PBR Materials:** Albedo, Normal, Roughness, Metallic/Wetness maps with real roughness breakup (scratches, wear, grime; `0.05–0.15` vs. `0.70–0.95`); skip for pure NPR.
6. **Texture Splatting:** Blend rock, grass, snow, and sand by world height, slope angle, and mask weight.
7. **Ambient Occlusion:** Ground crevices and contact points via SSAO, GTAO, or baked ORM occlusion channels.
8. **Global Illumination — Dynamic (SDFGI / Lumen) vs. Light Baking:** Real-time multi-bounce GI for dynamic worlds, or static light baking for fixed scenes; never double-apply to one light.
9. **HDRI / IBL, Raymarched Clouds & Rayleigh Scattering:** Real 360° `.exr`/`.hdr` IBL (never 4-plane box proxies on metals), cloud slabs, and Rayleigh sky.
10. **Virtual Shadow Maps (VSM) & Soft Shadows:** VSM caching + PCSS/SMRT contact-hardening shadows—sharp at contact, softer with distance.
11. **Reflections (Planar / SSR / Ray-Traced) & Interior Mapping:** Physical reflections on water/glass/asphalt; parallax Interior Mapping for 3D rooms behind windows.
12. **Subsurface Scattering (SSS):** Warm transmission and rim scatter through foliage, snow, skin, wax, and thin cloth.
13. **Volumetric Fog, Light & Crepuscular Rays:** Height-attenuated froxel fog and visible shafts through occluders and spotlights.
14. **Controlled Emissive Bloom:** High-threshold mipmap bloom (`emissive >= 2–8x`) + unshadowed `RectAreaLight` / GI bounce illuminating adjacent metal without haze.
15. **View Transform & Color Grade (AgX / ACES 2.0 / Khronos PBR Neutral):** `AgX` (highlight rolloff), `ACES 2.0` (film), `Khronos PBR Neutral` (exact albedos).

### Modern Production & GPU Extensions (50–63)
50. **Microfacet GGX BRDF & Multiscattering:** Multi-bounce rough metal/dielectric energy compensation (~2–4 ALU).
51. **Layered PBR (`KHR_materials_*`):** Clearcoat, Sheen, Anisotropy, Iridescence, Transmission, Volume, Dispersion, IOR.
52. **Screen-Space Bent Normals (`XeGTAO`):** Dominant unoccluded irradiance direction + scalar AO cutting crease light leaks (`~0.5–1.0 ms`).
53. **Parallax Occlusion Mapping (POM):** View-raymarched heightmaps + self-shadowing; adapt step count at grazing angles.
54. **Stochastic Sampling & Hex-Tiling:** Histogram-preserving hex UV patches breaking tiling (3x texture fetch).
55. **Triplanar World Mapping:** World X/Y/Z normal-blended projections removing cliff stretch (3x or 1-sample stochastic).
56. **Height-Lerp & Macro/Micro Detail Maps:** Heightmap masks + CNC/brushed micro-normals, edge wear, heat tint.
57. **Deferred & Mesh Decals:** Localized grime, cracks, silkscreen labels, fasteners in G-buffer/overlays; guard overdraw.
58. **Parallax-Corrected Cubemaps:** Box-projected local probes for `~0.1 ms` indoor reflections where SSR misses.
59. **ReSTIR DI / GI / PT:** Spatiotemporal reservoir resampling of lights & indirect bounces (hardware RT + denoising).
60. **Radiance Cascades & DDGI:** Angular/spatial cascades or ray-updated probes for leak-free GI at bounded VRAM/GPU cost.
61. **RT Denoising (`NRD`, `FSR RR`) & NRC:** 0.5–1 spp RT reconstruction (`~1.5–3.0 ms`; Vulkan lacks FSR RR/NRC).
62. **Temporal/ML Upscaling (`TAA`/`TSR`/`DLSS`/`FSR`/`XeSS`) & Frame Gen:** 50–67% internal scale with jitter + reactive masks.
63. **Dual Kawase Blur & Restrained Post-FX:** Downsample/upsample pyramid for glow/DoF at `~0.2 ms` bandwidth cost.

### Next-Gen OpenPBR, AAA Lighting & Offline Film (103–112)
103. **ASWF OpenPBR & MaterialX:** `fuzz_weight`, `coat_darkening`, `coat_ior=1.5` default (`1.5–1.6` automotive clearcoat), `thin_film_thickness` um, `transmission_dispersion_abbe_number=20`, `geometry_thin_walled`, `emission_luminance` nits, Schlick `color0`/`color82`.
104. **Discrete Stochastic Microflake & Glint BRDF:** Jakob multiscale sparkle for mica stone, snow, and flake car paint without normal-map aliasing.
105. **Photometric Units & IES:** Sun `~600k cd/m²` horizon disc (PBRT Table 4.1; `~1.6e9 cd/m²` zenith disc vs. `~100k lux` zenith horizontal illuminance), sky `8k cd/m²`, interior `100–1k cd/m²`, street `1–10 cd/m²`, Sunny-16 `EV100`, `.ies`.
106. **Shader Execution Reordering (`SER`) & Opacity Micromaps (`OMM`):** Reorders divergent RT rays + micro-triangle alpha states skipping AnyHit thrashing.
107. **Neural Ray Reconstruction (`DLSS RR`) & Reactive/Composition Masks:** `FSR` reactive mask (`autoReactiveMax=0.90`, `autoTcThreshold=0.05`) + `colorOpaqueOnly` curbing ghosting.
108. **Lumen Surface Cache Cards & Hardware RT Hit Lighting:** `>= 12` mesh cards (`r.Lumen.Visualize.CardPlacement 1`) + modular walls/floors/ceilings + Hit Lighting.
109. **Linearly Transformed Cosines (`LTC`) Polygonal Area Lights:** Analytic roughness-integrated specular/diffuse from rect/disk/tube emitters without RT noise.
110. **Energy-Preserving Rough Diffuse (`EON`):** Prevents flat chalky clay on high-roughness stone, dust, and matte cloth.
111. **Offline Cycles Production Pipeline:** Path Guiding + Light Tree + Adaptive (`0.005–0.02`) + `OIDN` (Albedo+Normal) + Shadow Catchers + Cryptomatte + OpenEXR `DWAA`/`ZIP` linear ACEScg/AgX.
112. **Offline UE5 `MRQ` Pipeline:** `Temporal Sample Count: 16–64` (AA `None`), `Engine Warm Up Count: 120` frames for sim/Lumen, OCIO.
