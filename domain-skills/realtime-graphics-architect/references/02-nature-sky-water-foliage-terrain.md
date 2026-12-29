# Domain D: Sky, Clouds, Water, Weather, Grass, Trees, Rocks & Terrain

### Core (21–28)
21. **Hydraulic Erosion:** Simulate droplet erosion and sediment transport to carve realistic mountain ridges, gullies, and alluvial fans at offline/bake cost.
22. **Gerstner Waves, Buoyancy & Jacobian Foam:** Displace water vertices with trochoidal waves, sample wave height for buoyancy, and spawn foam where Jacobian determinant compresses crests.
23. **Depth Absorption & Water Caustics:** Attenuate RGB absorption exponentially by water depth (Beer-Lambert) and project animated dual-layer caustics onto shallow beds.
24. **GPU Particles with Soft-Particle Fade:** Simulate thousands of rain, snow, spark, and smoke particles in GPU buffers with depth-fade against solid geometry to avoid clip seams.
25. **Fractal Lightning:** Generate midpoint-displaced or L-system branching arcs synchronized with transient shadow-casting point lights and wet reflections.
26. **Cloth Simulation:** Simulate wind drag, gravity, and constraint solving on sails, flags, capes, and banners.
27. **Voronoi Fracture:** Partition destructible meshes into convex hulls along impact-biased Voronoi sites for plausible debris chunks.
28. **Aerodynamics & High-Speed VFX:** Render wingtip vortices, Mach shock diamonds, and condensation vapor cones for aviation and supersonic motion.

### Modern Production & GPU Extensions (70–75)
70. **Vertex Animation Textures (VAT):** Bake fluid, cloth, or rigid-body destruction into position/normal textures sampled in the vertex shader; animates thousands of meshes at static-mesh GPU cost with higher VRAM footprint.
71. **Motion-Vector Flipbooks & Flowmap UV Advection:** Warp sprite-sheet frames and directional textures using optical-flow / velocity UVs for smooth 60–120 FPS smoke and rivers from compact 4x4 or 8x8 atlases.
72. **Curl Noise & Divergence-Free Vector Fields:** Compute curl of 3D simplex potential for incompressible swirling turbulence; drives organic ember, magic, and smoke motion on GPU without neighbor lookups.
73. **GPU SDF Particle/Fluid Collisions:** Evaluate global/local signed distance fields in compute shaders for cheap particle bounce and wet accumulation; O(1) texture lookups vs. triangle collisions.
74. **Pre-Fractured Swaps vs. Runtime Fracture & Rigid-Body Sleeping / BVH Broadphase:** Swap intact proxy for pre-cut chunks on impact and sleep stationary islands inside dynamic BVHs to avoid mid-frame hitches.
75. **Volumetric Smoke & Deep/Beer-Powder Self-Shadowing:** Approximate forward/back scattering and bright thin edges in dense smoke/explosion volumes for believable depth without full path tracing.

### Next-Gen Nature & Atmosphere (113–126)
113. **Scalable 4-LUT Physical Sky & Atmosphere:** Hillaire Transmittance LUT (`256x64`), Multi-Scattering LUT (`32x32`), Sky-View LUT (`192x108`), and froxel Aerial Perspective LUT (`32x32x32`) modeling Rayleigh + anisotropic Mie + ozone absorption at `< 0.4 ms`.
114. **Nubis Volumetric Cloudscapes & Ray-March Culling:** Perlin-Worley height/coverage `remap()`, cumulus anvil bias, dual-lobe Henyey-Greenstein `max(HG(0.6), silver * HG(0.99 - spread))`, Wrenninge dual Beer-Lambert + powder-sugar in-scatter, temporal reprojection + horizon & low-LOD depth culling cutting cost to `~1.2–2.0 ms`.
115. **Multi-Cascade FFT Ocean Spectrum (`Tessendorf` / `JONSWAP`):** Inverse-FFT height/slope/displacement cascades (`3–4` tileable scales e.g. `250 m / 45 m / 8 m`) eliminating periodic Gerstner tiling, paired with Jacobian eigenvalue crest foam and subsurface wave-crest scatter.
116. **2D Shallow Water Equations (`SWE`) & Interactive Wakes:** Heightfield velocity/pressure grid (`e.g. 256x256` local window) around boats, footsteps, and wading characters blended seamlessly into open-water waves (`~0.3 ms` compute).
117. **Directional River Flowmaps, Shoreline Wet-Sand & Snell's Window Underwater:** Dual-phase advected flow UVs around boulders, dark wet-sand meniscus foam band, `IOR 1.333` (`F0=0.02`) Schlick Fresnel, underwater waterline meniscus split + total internal reflection Snell's window (`48.6 deg` critical cone).
118. **Porous Surface Wetness Darkening & 4-State Rain/Puddle Ripples:** Lagarde dry/wet/drenched/puddle states: open porosity diffuse darkening `Diffuse *= lerp(1.0, 0.3, wet)`, specular flatten to water `F0=0.02` & upward normal `(0,0,1)` where `AccumulatedWater -> 1`, plus 4-layer time-shifted procedural rain-ripple normal rings masked by overhead rain occlusion.
119. **Procedural GPU Bezier Grass Blades & Clumping:** Compute/instanced segmented blades (`3–7` verts/blade) with non-linear curve `pow(t, curve)`, tapered width, Voronoi clump wind/facing coherence, root sky-AO darkening, view-angle grazing width compensation, and far-distance terrain albedo blend eliminating LOD pop.
120. **Interactive Foliage Bend Buffer & Dual-Sided Botanical Translucency:** Player/vehicle sphere/render-target trample displacement with spring recovery, `geometry_thin_walled` warm chlorophyll transmission, and alpha-to-coverage / mip-preserved alpha testing (`AlphaTest` cutout coverage scaling).
121. **Pivot Painter Hierarchical Tree Wind:** Encode pivot positions and parent-child hierarchy into UV/textures driving trunk sway -> branch flex -> leaf flutter in vertex shader at zero skeletal bone cost.
122. **Primary-Secondary-Tertiary Rock & Scree Hierarchy:** Macro cliff silhouettes -> medium fractured boulders -> scree/pebble debris skirts + procedural edge/cavity wear (`100%` silhouette readability at distance and close-up).
123. **Runtime Virtual Texturing (`RVT`) Terrain-to-Rock Seam Blending:** Sample world RVT height/normal/albedo along rock contact skirt (`~0.3–1.2 m` blend band) to erase hard polygon intersections at minimal shader cost.
124. **Nanite Virtualized Rigid Geometry & Tessellation Displacement:** Pixel-scale rigid mesh clusters up to `16M` instances with implicit pixel-shader tangents and fallback-mesh RT error tuning; excludes skeletal/WPO deformation unless supported displacement pipeline.
125. **Reoriented Normal Mapping (`RNM`) & Directional Weathering Masks:** Quaternion-accurate macro+micro normal composition (`n1.z += 1; n2.xy *= -1; normalize(n1*dot(n1,n2) - n2*n1.z)`) preserving steep cliff tilt, paired with world-up snow/moss/dust & cavity moisture accumulation.
126. **Biome Scatter Rules, Slope/Altitude Masks & Non-Uniform Blue-Noise Poisson Placement:** Ecologically plausible density clustering (`slope < 32 deg`, moisture/aspect masks, Poisson disk radii) avoiding robotic grid spacing.
