# Domain C, E & F: Camera Feel, Animation, Rigging, Characters, Audio & UI

## Domain C — Camera Math, Kinesthetics & Game Feel

### Core (16–20)
16. **Trauma-Based Perlin Camera Shake:** Store `trauma` in `[0,1]` with linear decay; drive camera offsets by `trauma^2` or `trauma^3` * Perlin/Simplex noise (rotational in 3D; zero raw `random()` jitter).
17. **Second-Order Dynamics & Spring-Damper Motion:** Parameterize frequency, damping ratio, and initial response for smooth camera tracking, UI springs, and procedural recoil.
18. **Hitstop (35–90 ms) & Impact Choreography:** Brief simulation freeze scaled to hit weight (`<= 120 ms` with active input buffering) paired with contact frames, anticipation, hitflash, and shockwaves.
19. **Input Forgiveness (Coyote Time, Input Buffering & Corner Correction):** Provide `80–150 ms` forgiveness windows and ledge nudges so controls feel fair and responsive.
20. **Velocity Motion Blur & Quaternion Rotation:** Subtle 180-degree shutter motion blur strictly at high speed; use Quaternions for 3D orientation to prevent gimbal lock.

### Modern Production & GPU Extensions (64–69)
64. **Motion Matching & Inertialization Blending:** Select best-fit pose/trajectory frames and blend via velocity-continuous cubic decay; eliminates state-machine pops at higher animation memory cost.
65. **Stride / Orientation / Slope Warping:** Dynamically adjust foot stride, pelvis yaw, and ankle pitch to velocity and terrain slope; prevents foot sliding without dozens of slope clips.
66. **Active Ragdolls & Physical Animation Blending:** Drive skeletal motors toward animated target poses via PD controllers for authentic stagger/collision at physics-solver CPU cost.
67. **Frame Pacing, Input Latency Reduction (`Reflex` / `Anti-Lag`) & VRR:** Align CPU simulation start just before GPU consumption and cap render queues; cuts latency by 1–2 frames at zero visual cost.
68. **Camera Collision Spring-Arm & Look-Ahead Framing:** Sweep sphere-cast spring arms with asymmetric zoom-in/out damping and velocity look-ahead; prevents wall clipping and camera whip.
69. **Real-Time Anticipation / Overshoot / Follow-Through Curves:** Apply analytical Bezier or spline impulse curves to attacks, doors, and UI transitions; adds tactile weight at negligible CPU cost.

### Next-Gen Impact & Camera Micro-Life (141–142)
141. **Multi-Sensory Impact Synchronization:** Couple hitstop, camera impulse, directional controller haptics, transient audio ducking, and contact VFX within `<= 16 ms`.
142. **Procedural Camera Handheld Micro-Sway & Breathing Settlement:** Low-amplitude (`0.15–0.4 Hz`) Perlin rotational drift automatically damped during precision aiming or UI reading.

## Domain E — Characters, Rigging, glTF Animation, Crowds & World AI

### Core (29–32)
29. **Character Asset Pipeline:** Orthographic turnaround -> clean edge-loop topology base mesh -> cloth/anatomy sculpt -> expressive facial rig.
30. **Video-to-Mocap & Inverse Kinematics (IK):** Extract clean reference motion to skeletal tracks and solve real-time two-bone/FABRIK IK for accurate foot and hand grounding.
31. **Flow Field Pathfinding & Local Avoidance (RVO/Boids):** Share integration and vector fields across sector portals for large crowds paired with reciprocal velocity obstacle avoidance.
32. **GOAP (Goal-Oriented Action Planning) / Utility AI:** Decouple world state preconditions, goals, and scored actions so NPCs replan dynamically when conditions shift.

### Modern Production & GPU Extensions (76–80)
76. **FACS Blend Shapes, Pose-Space Deformers & Dynamic Wrinkle Maps:** Corrective sculpts and tension-driven normal maps from joint angles and FACS weights; prevents shoulder/brow collapse at moderate memory/ALU cost.
77. **Anisotropic Kajiya-Kay / Marschner Hair Cards & Strand Grooming:** Primary/secondary shifted specular lobes on hair cards or compute strands; avoids plastic sheen while managing strand alpha-overdraw.
78. **Dual-Quaternion & GPU Compute Skinning:** Preserves limb volume under extreme twist without candy-wrapper collapse and offloads matrix palettes to compute buffers for crowd throughput.
79. **Hierarchical Pathfinding (`HPA*`), NavMesh Off-Mesh Links & Spatial Hash / Octree Partitioning:** Coarse cluster graphs + spatial hashes cutting long-range path CPU spikes from ms to us.
80. **Behavior Trees / StateTree & Distance-Based AI Tick Throttling:** Event-driven transitions + tiered LOD update rates by distance/visibility keeping large worlds under 2 ms AI CPU budget.

### Next-Gen Rigging & Portable Behavior (143–146)
143. **Blender NLA Slotted Action Baking & Root-Motion Export:** Stash multi-clip actions to NLA tracks, enable `Animation -> Sampling`, `Bake All Objects Animations`, `Reset pose bones between actions`, `Export Deformation Bones only` (`4` weights/vert), and preserve root-bone locomotion.
144. **Sparse Quantized Morph Targets (Shape Keys) & Facial Micro-Life:** Sparse glTF accessors + `KHR_meshopt_compression` for blendshapes paired with procedural eye saccades, asymmetric blinks (`3–5 s`), and additive breathing.
145. **`KHR_animation_pointer` & `KHR_interactivity` Portable Behavior Graphs:** JSON-pointer animation of material/light/camera uniforms and sandboxed in-GLB trigger/logic graphs.
146. **Secondary Physics Bone Chains (`VRMC_springBone-1.0` / `KawaiiPhysics`):** Verlet spring-damper hair, coat, and strap chains with sphere/capsule colliders and `center` space stabilization.

## Domain F — Spatial Audio, Mix Hierarchy & UX/UI

### Core (33–36)
33. **HRTF Spatial Audio, Raycast Occlusion & Convolution Reverb:** Position 3D sources binaurally, attenuate/low-pass through wall raycasts, and convolve room impulse responses.
34. **Adaptive Music (Vertical Layering & Horizontal Re-sequencing) + Mix Ducking:** Scale stems with tension, transition on musical bars, sidechain-duck ambience during critical cues, and vary pitch/gain subtly.
35. **Procedural Audio Synthesis:** Lightweight synth SFX via oscillators, filtered noise, and envelopes for tiny KB budgets or distinct retro/sci-fi timbres.
36. **Diegetic / Minimalist UX & Signed Distance Field (SDF / MSDF) UI:** Embed status/wayfinding into world cues instead of HUD boxes; render icons/text with MSDF at threshold `0.5` for razor-sharp edges at any DPI.

### Modern Production & GPU Extensions (81–84)
81. **Ray-Traced Acoustic Propagation, Diffraction & Early Reflections:** Trace coarse sound rays against simplified geometry for real-time occlusion, edge diffraction, and early bounce delays at bounded async budget.
82. **Voice Virtualization, Priority Culling & LUFS Loudness Normalization:** Rank active voices by perceptual priority, virtualize distant emitters preserving phase, and target `-14` to `-24` LUFS.
83. **9-Slice Scaling, Retained-Mode UI & Dirty-Flag Layout Batching:** Preserve crisp panel corners at any aspect ratio and rebuild UI draw buffers only when dirty.
84. **Colorblind-Safe Palettes, WCAG `>= 4.5:1` Contrast & Sub-Pixel Crisp Typography:** Luminance separation + distinct iconography + deuteranopia/protanopia/tritanopia-safe hues guaranteeing legibility.
