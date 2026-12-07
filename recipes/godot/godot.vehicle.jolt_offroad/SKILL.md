---
name: godot-vehicle-jolt-offroad
id: godot.vehicle.jolt_offroad
version: 1.0.0
level: 1
domain: godot
runtime: godot-4.7
---

# Godot 4.7 Jolt Physics 4-Wheel Independent-Torque Off-Road Vehicle

Deterministic headless **Godot 4.7.2 Jolt Physics** L1 simulation of a 3100 kg quad-motor off-road truck crossing a rocky creek bed and climbing an ascending incline ramp with real rigid-body boulder cascades, coupled shallow-water wave dynamics, and elastic riverbank fern trampling.

## Coupled Physical Architecture
1. **Triangulated Creek & Ramp Terrain (`StaticBody3D` + `ConcavePolygonShape3D`):** Deterministic analytical `terrain_h(x, z)` with flat start, `0.22 m` asymmetric rocky step bump at `z = 4.5 m`, recessed cobbled creek bed (`creek_z_start..creek_z_end`, water surface `y = -0.35 m`, bed floor `~ -0.72 m`), and C1-smooth ascending `incline_deg` ramp beyond `creek_z_end` (scales cleanly up to `duration_s = 10.0 s` for full-film telemetry).
2. **4-Wheel Independent-Torque Truck (`RigidBody3D`, `3100 kg`, `2.0 × 0.85 × 4.9 m`):** Per-wheel raycast suspension (`FL/FR/RL/RR`, `wheel_radius = 0.44 m`, `rest_len = 0.58 m`) with spring-damper forces, progressive hydraulic bump stops, anti-roll bars, sub-stepped Pacejka longitudinal/lateral traction with Kamm friction-circle slip attenuation, monotonic normal-force-driven radial `tire_squish` (`0..0.06 m`), and hydrodynamic wading drag.
3. **Dynamic Tumbling Creek Boulders (`boulder_count` Jolt `RigidBody3D`s):** Deterministic seeded mix of `SphereShape3D`, `BoxShape3D`, and faceted `ConvexPolygonShape3D` rocks (`35..140 kg`) that tumble on wheel/chassis impact, collide with each other and the terrain, splash the creek grid, and emit `rock_impacts` (`{t, x, y, z, intensity}`) for downstream foley synthesis.
4. **Coupled 2D Shallow-Water Creek Heightfield (`32×32` CFL-stable wave grid):** Damped wave PDE (`c = 2.4 m/s`, damping `0.986`, clamped `[-0.30, 0.30]`) driven by submerged wheel bow waves and moving boulders, exporting `creek_wake_rms`, `creek_peak_h`, and top active `wake_ripples`.
5. **Root-Pivoted Riverbank Fern Trample Field (`36` clusters):** Directional trampling within `2.4 m` (up to `65°`) with elastic recovery (`exp(-1.1 * dt)`) after the vehicle exits the creek.
6. **Independent-Torque Differential Yaw Probe:** Twin 4-wheel Jolt vehicle on an isolated flat dirt pad (`x = 120 m`) driven with asymmetric `left = +1.0, right = -0.4` motor torque for 60 ticks (`1.0 s`) to verify true differential yaw rate (`torque_yaw_rate_rad_s`).

## Call Example
```bash
godot --headless --fixed-fps 60 --path <in_dir> --script impl/jolt_offroad.gd -- <in_dir> <out_dir>
```
`<in_dir>` must contain `project.godot` (with `3d/physics_engine="Jolt Physics"`) and `params.json` (`seed`, `duration_s`, `throttle`, `steer_amp`, `boulder_count`, `creek_z_start`, `creek_z_end`, `incline_deg`). Emits bit-deterministic `telemetry.json` and `summary.json` (4-decimal quantized, sorted JSON keys).

## Failure Modes Caught by Verifier
- Kinematic rails / frozen suspension (`std_comp < 0.015` or static boulders `< 3` displaced `> 0.15 m`).
- Physics explosions (`max_boulder_vel >= 25.0 m/s` or any `NaN`/`Inf` telemetry).
- Wheel tunneling or bottomed-out chassis (`min_chassis_clearance_m < 0.12 m` or rollover tilt `>= 42°`).
- Decoupled cosmetic water or static foliage (`max_creek_wake_rms < 0.015`, `max_fern_bend_deg < 18°`, or non-recovering ferns `fern_recovery_ratio > 0.85`).
- Broken independent motor torque (`abs(torque_yaw_rate_rad_s) < 0.12 rad/s`) or uncoupled tire squish (`Pearson r < 0.85`).
