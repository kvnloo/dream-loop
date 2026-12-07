extends SceneTree

# godot.vehicle.jolt_offroad — Godot 4.7.2 Jolt Physics 4-wheel independent-torque
# off-road vehicle traversing a rocky creek bed with dynamic tumbling boulders,
# coupled 2D shallow-water heightfield, root-pivoted fern trample field, and
# twin independent-torque differential yaw verification probe.

const DT: float = 1.0 / 60.0
const WHEEL_RADIUS: float = 0.44
const REST_LEN: float = 0.58
const WATER_Y: float = -0.35
const CHASSIS_MASS: float = 3100.0
const CHASSIS_SIZE: Vector3 = Vector3(2.0, 0.85, 4.9)

const WHEEL_NAMES: Array[String] = ["FL", "FR", "RL", "RR"]
const WHEEL_MOUNTS: Array[Vector3] = [
	Vector3(-0.92, -0.22, 1.55),
	Vector3(0.92, -0.22, 1.55),
	Vector3(-0.92, -0.22, -1.55),
	Vector3(0.92, -0.22, -1.55),
]
const WHEEL_SIDE: Array[float] = [-1.0, 1.0, -1.0, 1.0]
const WHEEL_IS_FRONT: Array[bool] = [true, true, false, false]

# Suspension & drivetrain constants
const SPRING_K: float = 40000.0
const DAMPER_C: float = 5600.0
const ARB_K: float = 13500.0
const TIRE_STIFFNESS: float = 420000.0
const WHEEL_INERTIA: float = 3.2

# Shallow-water wave grid constants
const GRID_N: int = 32
const WAVE_C: float = 2.4
const WAVE_DAMP: float = 0.986
const WAVE_CLAMP: float = 0.30
const WATER_X_MIN: float = -8.0
const WATER_X_MAX: float = 8.0

# Fern trample constants
const FERN_COUNT: int = 36
const FERN_TRAMPLE_RADIUS: float = 2.4
const FERN_MAX_BEND_DEG: float = 65.0
const FERN_RECOVERY_RATE: float = 1.1

# Probe constants
const PROBE_ORIGIN: Vector3 = Vector3(120.0, 0.0, 0.0)
const PROBE_SETTLE_TICKS: int = 15
const PROBE_RUN_TICKS: int = 60

# Paths & params
var in_dir: String = ""
var out_dir: String = ""
var param_seed: int = 42
var param_duration_s: float = 5.0
var param_throttle: float = 0.82
var param_steer_amp: float = 0.14
var param_boulder_count: int = 32
var param_creek_z_start: float = 6.0
var param_creek_z_end: float = 20.0
var param_incline_deg: float = 16.0

var total_ticks: int = 300
var tick: int = 0
var physics_engine_name: String = "Jolt Physics"
var nan_count: int = 0

# Scene bodies
var chassis: RigidBody3D
var probe_chassis: RigidBody3D
var boulders: Array[RigidBody3D] = []
var boulder_radii: PackedFloat32Array = PackedFloat32Array()
var boulder_init: Array = []
var boulder_settled_pos: Array[Vector3] = []
var prev_boulder_vel: Array[Vector3] = []
var boulder_kick_cooldown: PackedInt32Array = PackedInt32Array()
var max_boulder_vel_seen: float = 0.0

# Wheel state (main truck & probe truck)
var wheel_omega: PackedFloat32Array = PackedFloat32Array([0.0, 0.0, 0.0, 0.0])
var wheel_spin: PackedFloat32Array = PackedFloat32Array([0.0, 0.0, 0.0, 0.0])
var wheel_prev_comp: PackedFloat32Array = PackedFloat32Array([0.38, 0.38, 0.38, 0.38])
var probe_omega: PackedFloat32Array = PackedFloat32Array([0.0, 0.0, 0.0, 0.0])
var probe_prev_comp: PackedFloat32Array = PackedFloat32Array([0.38, 0.38, 0.38, 0.38])

# Probe measurements
var probe_yaw_start: float = 0.0
var probe_yaw_end: float = 0.0
var probe_yaw_accum: float = 0.0
var probe_yaw_samples: int = 0
var torque_yaw_rate_rad_s: float = 0.0

# Shallow-water heightfield state
var water_z_min: float = 4.0
var water_z_max: float = 22.0
var water_dx: float = 1.0
var water_dz: float = 1.0
var h_prev: PackedFloat32Array = PackedFloat32Array()
var h_cur: PackedFloat32Array = PackedFloat32Array()
var h_next: PackedFloat32Array = PackedFloat32Array()

# Fern state
var fern_pos: Array[Vector3] = []
var fern_dir_x: PackedFloat32Array = PackedFloat32Array()
var fern_dir_z: PackedFloat32Array = PackedFloat32Array()
var fern_bend_deg: PackedFloat32Array = PackedFloat32Array()
var fern_peak_bend_deg: PackedFloat32Array = PackedFloat32Array()
var fern_init: Array = []

# Telemetry accumulators
var frames: Array = []
var all_comps: PackedFloat32Array = PackedFloat32Array()
var all_normals: PackedFloat32Array = PackedFloat32Array()
var all_squish: PackedFloat32Array = PackedFloat32Array()
var max_creek_wake_rms: float = 0.0
var max_creek_peak_h: float = 0.0
var max_fern_bend_seen: float = 0.0
var min_chassis_clearance: float = 999.0
var max_tilt_deg: float = 0.0
var incline_speed_sum: float = 0.0
var incline_speed_count: int = 0
var rock_impact_count: int = 0


func r4(v: float) -> float:
	if is_nan(v) or is_inf(v):
		nan_count += 1
		return 0.0
	var q: float = round(v * 10000.0) / 10000.0
	if q == 0.0:
		return 0.0
	return q


func smoothstep_f(edge0: float, edge1: float, x: float) -> float:
	var t: float = clampf((x - edge0) / maxf(edge1 - edge0, 0.0001), 0.0, 1.0)
	return t * t * (3.0 - 2.0 * t)


func terrain_h(x: float, z: float) -> float:
	# 1. Subtle natural trail micro-undulation
	var h: float = 0.015 * sin(0.65 * x + 0.3) * cos(0.55 * z)

	# 2. 0.22m asymmetric rocky step bump around z = 4.5
	var dz_step: float = (z - 4.5) / 0.85
	h += 0.22 * exp(-dz_step * dz_step) * (0.85 + 0.25 * sin(1.3 * x + 0.5))

	# 3. Recessed rocky creek bed (creek_z_start..creek_z_end)
	var creek_enter: float = smoothstep_f(param_creek_z_start - 0.8, param_creek_z_start + 2.8, z)
	var creek_exit: float = 1.0 - smoothstep_f(param_creek_z_end - 2.6, param_creek_z_end + 1.4, z)
	var creek_mask: float = creek_enter * creek_exit
	var cobbles: float = (
		0.065 * sin(1.4 * z + 0.9 * x)
		+ 0.045 * cos(2.3 * z - 1.7 * x)
		+ 0.030 * sin(3.1 * x + 0.7 * z)
	)
	h += creek_mask * (-0.72 + cobbles)

	# Slight riverbank rise outside |x| > 5.0
	var bank_excess: float = maxf(0.0, absf(x) - 5.0)
	h += 0.16 * bank_excess * (0.5 + 0.5 * creek_mask)

	# 4. Ascending incline_deg ramp beyond creek_z_end (C1 smooth entry)
	var dz_ramp: float = maxf(0.0, z - param_creek_z_end)
	if dz_ramp > 0.0:
		var slope: float = tan(deg_to_rad(param_incline_deg))
		var blend_w: float = 3.2
		if dz_ramp < blend_w:
			h += slope * (dz_ramp * dz_ramp) / (2.0 * blend_w)
		else:
			h += slope * (dz_ramp - 0.5 * blend_w)
		var ramp_mask: float = smoothstep_f(param_creek_z_end, param_creek_z_end + 3.0, z)
		h += ramp_mask * (0.065 * sin(1.15 * z + 0.8 * x) + 0.04 * cos(1.85 * z - 1.35 * x))

	return h


func _load_params() -> void:
	var args: PackedStringArray = OS.get_cmdline_user_args()
	if args.size() < 2:
		push_error("Expected CLI user args: -- <in_dir> <out_dir>")
		quit(2)
		return
	in_dir = args[0]
	out_dir = args[1]

	var pfile: String = in_dir.path_join("params.json")
	if FileAccess.file_exists(pfile):
		var txt: String = FileAccess.get_file_as_string(pfile)
		var parsed: Variant = JSON.parse_string(txt)
		if typeof(parsed) == TYPE_DICTIONARY:
			var d: Dictionary = parsed
			if d.has("seed"):
				param_seed = int(d["seed"])
			if d.has("duration_s"):
				param_duration_s = clampf(float(d["duration_s"]), 3.0, 12.0)
			if d.has("throttle"):
				param_throttle = clampf(float(d["throttle"]), 0.2, 1.5)
			if d.has("steer_amp"):
				param_steer_amp = clampf(float(d["steer_amp"]), 0.0, 0.45)
			if d.has("boulder_count"):
				param_boulder_count = clampi(int(d["boulder_count"]), 4, 96)
			if d.has("creek_z_start"):
				param_creek_z_start = float(d["creek_z_start"])
			if d.has("creek_z_end"):
				param_creek_z_end = float(d["creek_z_end"])
			if d.has("incline_deg"):
				param_incline_deg = clampf(float(d["incline_deg"]), 2.0, 30.0)

	total_ticks = int(round(param_duration_s * 60.0))
	if total_ticks < 180:
		total_ticks = 180


func _build_terrain() -> void:
	var terrain_body := StaticBody3D.new()
	terrain_body.name = "CreekTerrain"
	terrain_body.collision_layer = 1
	terrain_body.collision_mask = 0

	var mat := PhysicsMaterial.new()
	mat.friction = 0.85
	mat.bounce = 0.08
	terrain_body.physics_material_override = mat

	var x_min: float = -16.0
	var x_max: float = 16.0
	var z_min: float = -8.0
	var z_max: float = maxf(52.0, param_creek_z_end + param_duration_s * 9.0)

	var nx: int = 44
	var nz: int = int(ceil((z_max - z_min) / 0.6))
	var dx: float = (x_max - x_min) / float(nx)
	var dz: float = (z_max - z_min) / float(nz)

	var faces := PackedVector3Array()
	faces.resize(nx * nz * 6)
	var idx: int = 0
	for iz in range(nz):
		var z0: float = z_min + float(iz) * dz
		var z1: float = z0 + dz
		for ix in range(nx):
			var x0: float = x_min + float(ix) * dx
			var x1: float = x0 + dx
			var v00 := Vector3(x0, terrain_h(x0, z0), z0)
			var v10 := Vector3(x1, terrain_h(x1, z0), z0)
			var v01 := Vector3(x0, terrain_h(x0, z1), z1)
			var v11 := Vector3(x1, terrain_h(x1, z1), z1)
			# Tri 1
			faces[idx] = v00
			faces[idx + 1] = v10
			faces[idx + 2] = v11
			# Tri 2
			faces[idx + 3] = v00
			faces[idx + 4] = v11
			faces[idx + 5] = v01
			idx += 6

	var concave := ConcavePolygonShape3D.new()
	concave.backface_collision = true
	concave.set_faces(faces)

	var col := CollisionShape3D.new()
	col.shape = concave
	terrain_body.add_child(col)
	root.add_child(terrain_body)

	# Flat test pad at x = 120m for independent-torque yaw verification probe
	var pad := StaticBody3D.new()
	pad.name = "ProbePad"
	pad.collision_layer = 1
	pad.collision_mask = 0
	pad.physics_material_override = mat
	var pad_col := CollisionShape3D.new()
	var pad_box := BoxShape3D.new()
	pad_box.size = Vector3(36.0, 1.0, 40.0)
	pad_col.shape = pad_box
	pad.position = Vector3(PROBE_ORIGIN.x, -0.5, PROBE_ORIGIN.z + 5.0)
	pad.add_child(pad_col)
	root.add_child(pad)


func _create_truck(truck_name: String, start_pos: Vector3, col_layer: int, col_mask: int) -> RigidBody3D:
	var body := RigidBody3D.new()
	body.name = truck_name
	body.mass = CHASSIS_MASS
	body.collision_layer = col_layer
	body.collision_mask = col_mask
	body.can_sleep = false
	body.linear_damp = 0.04
	body.angular_damp = 0.15

	var mat := PhysicsMaterial.new()
	mat.friction = 0.45
	mat.bounce = 0.05
	body.physics_material_override = mat

	var col := CollisionShape3D.new()
	var box := BoxShape3D.new()
	box.size = CHASSIS_SIZE
	col.shape = box
	body.add_child(col)

	body.position = start_pos
	root.add_child(body)
	return body


func _make_rock_convex(radius: float, sx: float, sy: float, sz: float, rng: RandomNumberGenerator) -> ConvexPolygonShape3D:
	var pts := PackedVector3Array()
	var phi: float = (1.0 + sqrt(5.0)) * 0.5
	var raw: Array[Vector3] = [
		Vector3(-1, phi, 0), Vector3(1, phi, 0), Vector3(-1, -phi, 0), Vector3(1, -phi, 0),
		Vector3(0, -1, phi), Vector3(0, 1, phi), Vector3(0, -1, -phi), Vector3(0, 1, -phi),
		Vector3(phi, 0, -1), Vector3(phi, 0, 1), Vector3(-phi, 0, -1), Vector3(-phi, 0, 1),
	]
	for v in raw:
		var n: Vector3 = v.normalized()
		var jitter: float = rng.randf_range(0.84, 1.12)
		pts.append(Vector3(n.x * radius * sx * jitter, n.y * radius * sy * jitter, n.z * radius * sz * jitter))
	var shape := ConvexPolygonShape3D.new()
	shape.points = pts
	return shape


func _spawn_boulders(rng: RandomNumberGenerator) -> void:
	var rock_mat := PhysicsMaterial.new()
	rock_mat.friction = 0.85
	rock_mat.bounce = 0.14

	var z_lo: float = param_creek_z_start + 1.8
	var z_hi: float = maxf(z_lo + 2.0, param_creek_z_end - 2.2)

	var placed_xz: Array[Vector2] = []
	for i in range(param_boulder_count):
		# Concentrate first ~45% of boulders along wheel tracks & creek center so the truck
		# reliably strikes, kicks, and tumbles boulders through the creek bed.
		var bx: float = 0.0
		var bz: float = 0.0
		var radius: float = rng.randf_range(0.15, 0.25)
		var sx: float = rng.randf_range(0.84, 1.22)
		var sy: float = rng.randf_range(0.72, 0.96)
		var sz: float = rng.randf_range(0.84, 1.22)

		for _attempt in range(20):
			if i < int(param_boulder_count * 0.45):
				var lane_pick: int = i % 3
				if lane_pick == 0:
					bx = rng.randf_range(-1.45, -0.35)
				elif lane_pick == 1:
					bx = rng.randf_range(0.35, 1.45)
				else:
					bx = rng.randf_range(-0.65, 0.65)
				bz = rng.randf_range(z_lo, z_hi)
			else:
				bx = rng.randf_range(-4.0, 4.0)
				bz = rng.randf_range(z_lo, z_hi)

			var clear: bool = true
			for p in placed_xz:
				if p.distance_to(Vector2(bx, bz)) < 0.85:
					clear = false
					break
			if clear:
				break

		placed_xz.append(Vector2(bx, bz))
		var eff_half_y: float = radius * sy
		var by: float = terrain_h(bx, bz) + eff_half_y + 0.01

		var b := RigidBody3D.new()
		b.name = "Boulder_%02d" % i
		b.mass = rng.randf_range(35.0, 140.0)
		b.collision_layer = 4
		b.collision_mask = 1 | 2 | 4
		b.can_sleep = false
		b.continuous_cd = true
		b.linear_damp = 0.55
		b.angular_damp = 1.65 if (i % 3 == 0) else 0.95
		b.physics_material_override = rock_mat

		var col := CollisionShape3D.new()
		var shape_kind: int = i % 3
		if shape_kind == 0:
			var sp := SphereShape3D.new()
			sp.radius = radius * (sx + sy + sz) / 3.0
			col.shape = sp
			by = terrain_h(bx, bz) + sp.radius + 0.01
			eff_half_y = sp.radius
		elif shape_kind == 1:
			var bx_s := BoxShape3D.new()
			bx_s.size = Vector3(radius * 2.0 * sx, radius * 2.0 * sy, radius * 2.0 * sz)
			col.shape = bx_s
		else:
			col.shape = _make_rock_convex(radius, sx, sy, sz, rng)

		b.add_child(col)
		b.position = Vector3(bx, by, bz)
		root.add_child(b)

		boulders.append(b)
		boulder_radii.append(maxf(eff_half_y, radius))
		boulder_init.append([r4(bx), r4(by), r4(bz), r4(radius), r4(sx), r4(sy), r4(sz)])
		boulder_settled_pos.append(Vector3(bx, by, bz))
		prev_boulder_vel.append(Vector3.ZERO)
		boulder_kick_cooldown.append(0)


func _init_water_grid() -> void:
	water_z_min = param_creek_z_start - 2.0
	water_z_max = param_creek_z_end + 2.0
	water_dx = (WATER_X_MAX - WATER_X_MIN) / float(GRID_N - 1)
	water_dz = (water_z_max - water_z_min) / float(GRID_N - 1)
	var cells: int = GRID_N * GRID_N
	h_prev.resize(cells)
	h_cur.resize(cells)
	h_next.resize(cells)
	h_prev.fill(0.0)
	h_cur.fill(0.0)
	h_next.fill(0.0)


func _init_ferns(rng: RandomNumberGenerator) -> void:
	fern_dir_x.resize(FERN_COUNT)
	fern_dir_z.resize(FERN_COUNT)
	fern_bend_deg.resize(FERN_COUNT)
	fern_peak_bend_deg.resize(FERN_COUNT)
	fern_dir_x.fill(0.0)
	fern_dir_z.fill(1.0)
	fern_bend_deg.fill(0.0)
	fern_peak_bend_deg.fill(0.0)

	for i in range(FERN_COUNT):
		var side: float = -1.0 if (i % 2 == 0) else 1.0
		var fx: float
		var fz: float
		if i < 20:
			# Close creek-bank ferns within trample corridor so wheels/chassis brush past them
			fx = side * rng.randf_range(1.25, 2.35)
			fz = rng.randf_range(param_creek_z_start - 1.5, param_creek_z_end - 0.8)
		else:
			# Outer bank ferns flanking wider creek corridor
			fx = side * rng.randf_range(2.4, 4.4)
			fz = rng.randf_range(param_creek_z_start - 2.5, param_creek_z_end + 0.5)
		var fy: float = terrain_h(fx, fz)
		fern_pos.append(Vector3(fx, fy, fz))
		fern_init.append([r4(fx), r4(fy), r4(fz)])


func _initialize() -> void:
	physics_engine_name = str(ProjectSettings.get_setting("physics/3d/physics_engine", "Jolt Physics"))
	_load_params()
	if in_dir == "" or out_dir == "":
		return

	var rng := RandomNumberGenerator.new()
	rng.seed = param_seed

	_build_terrain()

	var start_y: float = terrain_h(0.0, 0.0) + 1.02
	chassis = _create_truck("RivianOffroadTruck", Vector3(0.0, start_y, 0.0), 2, 1 | 4)
	probe_chassis = _create_truck("TorqueYawProbeTruck", Vector3(PROBE_ORIGIN.x, 1.02, PROBE_ORIGIN.z), 8, 1)

	_spawn_boulders(rng)
	_init_water_grid()
	_init_ferns(rng)


func _stamp_water(wx: float, wz: float, amp: float, fwd_dir: Vector2) -> void:
	var fx: float = (wx - WATER_X_MIN) / water_dx
	var fz: float = (wz - water_z_min) / water_dz
	var cx: int = int(round(fx))
	var cz: int = int(round(fz))
	if cx <= 1 or cx >= GRID_N - 2 or cz <= 1 or cz >= GRID_N - 2:
		return
	for oz in range(-1, 2):
		for ox in range(-1, 2):
			var ix: int = cx + ox
			var iz: int = cz + oz
			var d2: float = float(ox * ox + oz * oz)
			var w: float = exp(-d2 * 0.85)
			var bow: float = 0.0
			if fwd_dir.length_squared() > 0.01:
				bow = float(ox) * fwd_dir.x + float(oz) * fwd_dir.y
			var delta_h: float = amp * w * (0.65 * bow - 0.35)
			var idx: int = iz * GRID_N + ix
			h_cur[idx] = clampf(h_cur[idx] + delta_h, -WAVE_CLAMP, WAVE_CLAMP)


func _step_water() -> Array:
	var c2dt2: float = WAVE_C * WAVE_C * DT * DT
	var inv_dx2: float = 1.0 / (water_dx * water_dx)
	var inv_dz2: float = 1.0 / (water_dz * water_dz)

	var sum_sq: float = 0.0
	var peak_h: float = 0.0

	for iz in range(GRID_N):
		for ix in range(GRID_N):
			var idx: int = iz * GRID_N + ix
			if ix == 0 or ix == GRID_N - 1 or iz == 0 or iz == GRID_N - 1:
				h_next[idx] = 0.0
				continue
			var hc: float = h_cur[idx]
			var lap: float = (
				(h_cur[idx - 1] + h_cur[idx + 1] - 2.0 * hc) * inv_dx2
				+ (h_cur[idx - GRID_N] + h_cur[idx + GRID_N] - 2.0 * hc) * inv_dz2
			)
			var hn: float = (2.0 * hc - h_prev[idx] + c2dt2 * lap) * WAVE_DAMP
			hn = clampf(hn, -WAVE_CLAMP, WAVE_CLAMP)
			h_next[idx] = hn
			sum_sq += hn * hn
			var ah: float = absf(hn)
			if ah > peak_h:
				peak_h = ah

	# Rotate buffers
	var tmp: PackedFloat32Array = h_prev
	h_prev = h_cur
	h_cur = h_next
	h_next = tmp

	var rms: float = sqrt(sum_sq / float(GRID_N * GRID_N))
	if rms > max_creek_wake_rms:
		max_creek_wake_rms = rms
	if peak_h > max_creek_peak_h:
		max_creek_peak_h = peak_h

	# Collect top 8 active wake ripples for downstream shader coupling
	var candidates: Array = []
	for iz in range(1, GRID_N - 1):
		for ix in range(1, GRID_N - 1):
			var hv: float = h_cur[iz * GRID_N + ix]
			if absf(hv) > 0.015:
				var wx: float = WATER_X_MIN + float(ix) * water_dx
				var wz: float = water_z_min + float(iz) * water_dz
				candidates.append([absf(hv), wx, wz, hv])
	candidates.sort_custom(func(a, b): return a[0] > b[0])
	var ripples: Array = []
	var keep: int = mini(8, candidates.size())
	for k in range(keep):
		var c_item: Array = candidates[k]
		ripples.append([r4(c_item[1]), r4(c_item[2]), r4(c_item[3])])

	return [rms, peak_h, ripples]


func _step_ferns(wheel_world_positions: Array[Vector3]) -> Array:
	var decay: float = exp(-FERN_RECOVERY_RATE * DT)
	var cur_max_bend: float = 0.0
	var out_ferns: Array = []

	var ch_pos: Vector3 = chassis.global_position
	var ch_vel: Vector3 = chassis.linear_velocity
	var ch_vel_xz := Vector2(ch_vel.x, ch_vel.z)

	for i in range(FERN_COUNT):
		var fp: Vector3 = fern_pos[i]
		# Elastic recovery
		fern_bend_deg[i] *= decay

		# Find closest interaction point among chassis center & 4 wheels
		var best_dist: float = Vector2(fp.x - ch_pos.x, fp.z - ch_pos.z).length()
		var push_src := Vector2(ch_pos.x, ch_pos.z)
		for wp in wheel_world_positions:
			var d: float = Vector2(fp.x - wp.x, fp.z - wp.z).length()
			if d < best_dist:
				best_dist = d
				push_src = Vector2(wp.x, wp.z)

		if best_dist < FERN_TRAMPLE_RADIUS:
			var proximity: float = clampf(1.0 - best_dist / FERN_TRAMPLE_RADIUS, 0.0, 1.0)
			var speed_boost: float = clampf(ch_vel_xz.length() / 4.5, 0.35, 1.2)
			var target_bend: float = clampf(FERN_MAX_BEND_DEG * pow(proximity, 0.65) * speed_boost, 0.0, FERN_MAX_BEND_DEG)
			if target_bend > fern_bend_deg[i]:
				fern_bend_deg[i] = lerpf(fern_bend_deg[i], target_bend, 0.45)
			var away := Vector2(fp.x - push_src.x, fp.z - push_src.y)
			var dir_v := away.normalized() * 0.65 + (ch_vel_xz.normalized() * 0.35 if ch_vel_xz.length() > 0.2 else Vector2(0.0, 1.0) * 0.35)
			if dir_v.length_squared() > 0.0001:
				dir_v = dir_v.normalized()
				fern_dir_x[i] = dir_v.x
				fern_dir_z[i] = dir_v.y

		if fern_bend_deg[i] > fern_peak_bend_deg[i]:
			fern_peak_bend_deg[i] = fern_bend_deg[i]
		if fern_bend_deg[i] > cur_max_bend:
			cur_max_bend = fern_bend_deg[i]
		if fern_bend_deg[i] > max_fern_bend_seen:
			max_fern_bend_seen = fern_bend_deg[i]

		out_ferns.append([
			r4(fp.x),
			r4(fp.z),
			r4(fern_dir_x[i]),
			r4(fern_dir_z[i]),
			r4(fern_bend_deg[i]),
		])

	return [cur_max_bend, out_ferns]


func _step_vehicle(
	body: RigidBody3D,
	space_state: PhysicsDirectSpaceState3D,
	omegas: PackedFloat32Array,
	prev_comps: PackedFloat32Array,
	spin_arr: PackedFloat32Array,
	steer_rad: float,
	motor_torques: Array[float],
	is_main: bool
) -> Dictionary:
	var xf: Transform3D = body.global_transform
	var basis: Basis = xf.basis
	var up: Vector3 = basis.y.normalized()
	var fwd: Vector3 = basis.z.normalized()
	var lat: Vector3 = basis.x.normalized()
	var body_pos: Vector3 = xf.origin

	var ray_lift: float = 0.16
	var max_ray: float = REST_LEN + WHEEL_RADIUS + ray_lift
	var exclude_rids: Array[RID] = [body.get_rid()]
	var ray_mask: int = (1 | 4) if is_main else 1

	var comps: PackedFloat32Array = PackedFloat32Array([0.0, 0.0, 0.0, 0.0])
	var grounded: Array[bool] = [false, false, false, false]
	var susp_lens: PackedFloat32Array = PackedFloat32Array([REST_LEN, REST_LEN, REST_LEN, REST_LEN])
	var mount_offsets: Array[Vector3] = []
	var wheel_positions: Array[Vector3] = []
	var hit_normals: Array[Vector3] = []

	# Pass 1: raycasts for all 4 wheels
	for i in range(4):
		var m_off: Vector3 = basis * WHEEL_MOUNTS[i]
		mount_offsets.append(m_off)
		var m_world: Vector3 = body_pos + m_off
		var ray_from: Vector3 = m_world + up * ray_lift
		var ray_to: Vector3 = ray_from - up * max_ray
		var query := PhysicsRayQueryParameters3D.create(ray_from, ray_to, ray_mask, exclude_rids)
		var hit: Dictionary = space_state.intersect_ray(query)
		if not hit.is_empty():
			var hit_pos: Vector3 = hit["position"]
			var hit_n: Vector3 = hit["normal"]
			var dist_from_mount: float = (ray_from - hit_pos).length() - ray_lift
			var slen: float = clampf(dist_from_mount - WHEEL_RADIUS, 0.0, REST_LEN)
			susp_lens[i] = slen
			comps[i] = clampf((REST_LEN - slen) / REST_LEN, 0.0, 1.0)
			grounded[i] = true
			wheel_positions.append(m_world - up * slen)
			hit_normals.append(hit_n)
		else:
			susp_lens[i] = REST_LEN
			comps[i] = 0.0
			grounded[i] = false
			wheel_positions.append(m_world - up * REST_LEN)
			hit_normals.append(up)

	# Pass 2: suspension + anti-roll bar + Pacejka tire forces + wheel spin
	var wheel_telemetry: Array = []
	var sum_submersion: float = 0.0

	for i in range(4):
		var pair_idx: int = (1 - i) if i < 2 else (5 - i)
		var comp: float = comps[i]
		var wpos: Vector3 = wheel_positions[i]
		var m_off: Vector3 = mount_offsets[i]
		var w_steer: float = steer_rad if WHEEL_IS_FRONT[i] else 0.0

		var w_fwd: Vector3 = fwd.rotated(up, w_steer).normalized()
		var w_lat: Vector3 = lat.rotated(up, w_steer).normalized()

		# Point velocity at wheel hub
		var hub_off: Vector3 = wpos - body_pos
		var pt_vel: Vector3 = body.linear_velocity + body.angular_velocity.cross(hub_off)

		var sub: float = 0.0
		if is_main and wpos.z >= water_z_min and wpos.z <= water_z_max:
			var bottom_y: float = wpos.y - WHEEL_RADIUS
			sub = clampf((WATER_Y - bottom_y) / (2.0 * WHEEL_RADIUS), 0.0, 1.0)
		sum_submersion += sub

		var f_normal: float = 0.0
		var slip: float = 0.0

		if grounded[i]:
			var travel: float = REST_LEN - susp_lens[i]
			var comp_vel: float = clampf((comp - prev_comps[i]) * REST_LEN / DT, -5.0, 5.0)
			var body_up_vel: float = clampf(-pt_vel.dot(up), -5.0, 5.0)
			var eff_vel: float = 0.5 * comp_vel + 0.5 * body_up_vel

			var bump_stop: float = 0.0
			if comp > 0.72:
				bump_stop = 4.2 * SPRING_K * (comp - 0.72) * REST_LEN

			var arb_f: float = 0.0
			if grounded[pair_idx]:
				arb_f = ARB_K * (comp - comps[pair_idx]) * REST_LEN

			f_normal = maxf(0.0, SPRING_K * travel + bump_stop + DAMPER_C * eff_vel + arb_f)
			f_normal = minf(f_normal, 42000.0)

			# Apply suspension normal force along strut (blended slightly toward hit normal for slope realism)
			var susp_dir: Vector3 = (up * 0.85 + hit_normals[i] * 0.15).normalized()
			body.apply_force(susp_dir * f_normal, m_off)

			# Sub-stepped Pacejka longitudinal traction & electric motor wheel spin
			var v_long: float = pt_vel.dot(w_fwd)
			var v_lat: float = pt_vel.dot(w_lat)
			var mu_long: float = (1.08 * (1.0 - 0.16 * sub)) if is_main else 1.05
			var mu_lat: float = (1.15 * (1.0 - 0.14 * sub)) if is_main else 0.42
			var t_cmd: float = motor_torques[i]

			var f_long_accum: float = 0.0
			var substeps: int = 4
			var sub_dt: float = DT / float(substeps)
			var om: float = omegas[i]
			var last_kappa: float = 0.0
			for _s in range(substeps):
				var v_denom: float = maxf(absf(v_long), 1.4)
				var kappa: float = clampf((om * WHEEL_RADIUS - v_long) / v_denom, -1.0, 1.0)
				last_kappa = kappa
				var bx: float = 7.5 * kappa
				var pacejka_l: float = sin(1.45 * atan(bx - 0.45 * (bx - atan(bx))))
				var fl: float = mu_long * f_normal * pacejka_l
				f_long_accum += fl
				var net_tau: float = t_cmd - fl * WHEEL_RADIUS - 6.0 * om
				om = clampf(om + (net_tau / WHEEL_INERTIA) * sub_dt, -45.0, 55.0)
			omegas[i] = om
			var f_long: float = f_long_accum / float(substeps)
			slip = absf(last_kappa)

			# Lateral Pacejka grip force with Kamm friction-circle longitudinal slip attenuation
			var alpha: float = atan2(-v_lat, maxf(absf(v_long), 1.0))
			var lat_slip_atten: float = 1.0 / (1.0 + 3.2 * slip)
			var f_lat: float = mu_lat * lat_slip_atten * f_normal * sin(1.4 * atan(7.2 * alpha))
			# Combined slip friction circle clamp
			var max_grip: float = maxf(mu_long, mu_lat) * f_normal * 1.05
			var f_planar_len: float = sqrt(f_long * f_long + f_lat * f_lat)
			if f_planar_len > max_grip and f_planar_len > 0.001:
				var sc: float = max_grip / f_planar_len
				f_long *= sc
				f_lat *= sc

			# Apply tire forces slightly below mount (realistic roll center height to prevent artificial flip)
			var tire_off: Vector3 = m_off - up * (susp_lens[i] * 0.25)
			body.apply_force(w_fwd * f_long + w_lat * f_lat, tire_off)
		else:
			# Airborne wheel free-spin
			var om_air: float = clampf(omegas[i] + ((motor_torques[i] - 8.0 * omegas[i]) / WHEEL_INERTIA) * DT, -45.0, 55.0)
			omegas[i] = om_air

		prev_comps[i] = comp
		if is_main:
			spin_arr[i] += omegas[i] * DT

		# Monotonic radial tire sidewall compression driven by wheel normal force (0..0.06m)
		var squish: float = clampf((f_normal / TIRE_STIFFNESS) * (1.0 - 0.04 * (f_normal / 42000.0)), 0.0, 0.06)
		var rpm: float = omegas[i] * 60.0 / TAU

		if is_main:
			all_comps.append(comp)
			all_normals.append(f_normal)
			all_squish.append(squish)

			# Stamp wake impulse into creek wave grid when submerged
			if sub > 0.02:
				var wspd: float = Vector2(pt_vel.x, pt_vel.z).length()
				var fwd2 := Vector2(pt_vel.x, pt_vel.z)
				if fwd2.length() > 0.1:
					fwd2 = fwd2.normalized()
				else:
					fwd2 = Vector2(w_fwd.x, w_fwd.z).normalized()
				var amp: float = 0.0062 * sub * clampf(wspd / 4.5, 0.25, 1.4)
				_stamp_water(wpos.x, wpos.z, amp, fwd2)

			wheel_telemetry.append({
				"name": WHEEL_NAMES[i],
				"pos": [r4(wpos.x), r4(wpos.y), r4(wpos.z)],
				"compression": r4(comp),
				"tire_squish": r4(squish),
				"normal_force": r4(f_normal),
				"rpm": r4(rpm),
				"spin_rad": r4(spin_arr[i]),
				"steer_rad": r4(w_steer),
				"slip": r4(slip),
				"submersion": r4(sub),
			})

	# Hydrodynamic creek drag & aero drag on main chassis
	if is_main:
		var vel: Vector3 = body.linear_velocity
		var spd: float = vel.length()
		if sum_submersion > 0.01:
			var f_hydro: Vector3 = -vel * (380.0 * sum_submersion * (1.0 + 0.30 * spd))
			body.apply_central_force(f_hydro)
		body.apply_central_force(-vel * (2.2 * spd))

	return {
		"wheels": wheel_telemetry,
		"wheel_positions": wheel_positions,
	}


func _interact_wheels_with_boulders(wheel_positions: Array[Vector3]) -> void:
	var ch_vel: Vector3 = chassis.linear_velocity
	var ch_fwd: Vector3 = chassis.global_transform.basis.z.normalized()
	var ch_pos: Vector3 = chassis.global_position
	var ch_speed: float = ch_vel.length()

	for i in range(boulders.size()):
		if boulder_kick_cooldown[i] > 0:
			boulder_kick_cooldown[i] -= 1
		var b: RigidBody3D = boulders[i]
		var bp: Vector3 = b.global_position
		var br: float = boulder_radii[i]

		# Water damping & splash for moving boulders inside the creek
		if bp.z >= water_z_min and bp.z <= water_z_max and bp.y < WATER_Y + br:
			var bv: Vector3 = b.linear_velocity
			b.apply_central_force(-bv * (24.0 + 14.0 * bv.length()))
			if bv.length() > 0.55:
				var bdir := Vector2(bv.x, bv.z).normalized()
				_stamp_water(bp.x, bp.z, clampf(bv.length() * 0.0035, 0.0, 0.014), bdir)

		if boulder_kick_cooldown[i] > 0:
			continue

		# Deflect boulders laterally if they pass under front/belly skidplate (prevents unnatural high-centering)
		var local_bp: Vector3 = chassis.global_transform.affine_inverse() * bp
		if absf(local_bp.x) < 1.1 and absf(local_bp.z) < 2.55 and local_bp.y < -0.15 and local_bp.y > -1.15:
			var lat_sign: float = -1.0 if local_bp.x < 0.0 else 1.0
			var side_dir: Vector3 = (chassis.global_transform.basis.x * lat_sign * 0.8 + ch_fwd * 0.4 + Vector3(0.0, 0.15, 0.0)).normalized()
			var dv_skid: float = clampf(0.45 * maxf(ch_speed, 2.0), 0.7, 2.8)
			b.apply_impulse(side_dir * (b.mass * dv_skid), Vector3(0.0, br * 0.3, 0.0))
			boulder_kick_cooldown[i] = 14
			continue

		# Check tire-vs-boulder physical contact & impulse transfer
		for wi in range(4):
			var wp: Vector3 = wheel_positions[wi]
			var diff: Vector3 = bp - wp
			var dist: float = diff.length()
			var contact_r: float = WHEEL_RADIUS + br + 0.14
			if dist < contact_r:
				var push_dir: Vector3 = diff.normalized() if dist > 0.01 else ch_fwd
				push_dir.y = maxf(push_dir.y, 0.18)
				push_dir = push_dir.normalized()

				var kick_dir: Vector3 = (push_dir * 0.68 + ch_fwd * 0.32 + Vector3(0.0, 0.20, 0.0)).normalized()
				var rel_speed: float = clampf(maxf(ch_speed, 2.0), 1.5, 7.5)
				var dv: float = clampf(0.55 * rel_speed * (1.0 - dist / contact_r + 0.35), 0.6, 3.6)
				var imp: Vector3 = kick_dir * (b.mass * dv)
				# Apply off-center impulse so boulder realistically tumbles & spins
				var hit_off: Vector3 = (wp - bp).normalized() * (br * 0.45)
				b.apply_impulse(imp, hit_off)
				boulder_kick_cooldown[i] = 14
				# Reaction impulse on truck chassis (bounded for numerical stability)
				var react: Vector3 = -imp * 0.22
				if react.length() > 1100.0:
					react = react.normalized() * 1100.0
				chassis.apply_impulse(react, wp - ch_pos)
				break


func _compute_clearance_and_tilt() -> void:
	var xf: Transform3D = chassis.global_transform
	var up: Vector3 = xf.basis.y.normalized()
	var tilt: float = rad_to_deg(acos(clampf(up.y, -1.0, 1.0)))
	if tilt > max_tilt_deg:
		max_tilt_deg = tilt

	var hx: float = CHASSIS_SIZE.x * 0.5
	var hy: float = CHASSIS_SIZE.y * 0.5
	var hz: float = CHASSIS_SIZE.z * 0.5
	var corners: Array[Vector3] = [
		Vector3(-hx, -hy, -hz),
		Vector3(hx, -hy, -hz),
		Vector3(-hx, -hy, hz),
		Vector3(hx, -hy, hz),
		Vector3(0.0, -hy, 0.0),
	]
	for c in corners:
		var wc: Vector3 = xf * c
		var clr: float = wc.y - terrain_h(wc.x, wc.z)
		if clr < min_chassis_clearance:
			min_chassis_clearance = clr


func _pearson_r(xs: PackedFloat32Array, ys: PackedFloat32Array) -> float:
	var n: int = mini(xs.size(), ys.size())
	if n < 2:
		return 0.0
	var sx: float = 0.0
	var sy: float = 0.0
	for i in range(n):
		sx += xs[i]
		sy += ys[i]
	var mx: float = sx / float(n)
	var my: float = sy / float(n)
	var num: float = 0.0
	var dx2: float = 0.0
	var dy2: float = 0.0
	for i in range(n):
		var dx: float = xs[i] - mx
		var dy: float = ys[i] - my
		num += dx * dy
		dx2 += dx * dx
		dy2 += dy * dy
	var den: float = sqrt(dx2 * dy2)
	if den < 1e-9:
		return 0.0
	return num / den


func _write_outputs() -> void:
	DirAccess.make_dir_recursive_absolute(out_dir)

	# Compute suspension mean/std
	var n_comp: int = all_comps.size()
	var mean_comp: float = 0.0
	if n_comp > 0:
		for c in all_comps:
			mean_comp += c
		mean_comp /= float(n_comp)
	var var_comp: float = 0.0
	if n_comp > 0:
		for c in all_comps:
			var d: float = c - mean_comp
			var_comp += d * d
		var_comp /= float(n_comp)
	var std_comp: float = sqrt(var_comp)

	# Boulder displacement vs settled baseline
	var displaced_gt_015: int = 0
	for i in range(boulders.size()):
		var disp: float = boulders[i].global_position.distance_to(boulder_settled_pos[i])
		if disp > 0.15:
			displaced_gt_015 += 1

	# Fern elastic recovery ratio across all significantly trampled ferns
	var rec_sum: float = 0.0
	var rec_cnt: int = 0
	for i in range(FERN_COUNT):
		if fern_peak_bend_deg[i] >= 15.0:
			rec_sum += fern_bend_deg[i] / fern_peak_bend_deg[i]
			rec_cnt += 1
	var fern_recovery_ratio: float = (rec_sum / float(rec_cnt)) if rec_cnt > 0 else 1.0

	var tire_r: float = _pearson_r(all_normals, all_squish)
	var end_z: float = chassis.global_position.z
	var climb_spd: float = (incline_speed_sum / float(incline_speed_count)) if incline_speed_count > 0 else 0.0

	var params_dict := {
		"boulder_count": param_boulder_count,
		"creek_z_end": r4(param_creek_z_end),
		"creek_z_start": r4(param_creek_z_start),
		"duration_s": r4(param_duration_s),
		"incline_deg": r4(param_incline_deg),
		"seed": param_seed,
		"steer_amp": r4(param_steer_amp),
		"throttle": r4(param_throttle),
	}

	var telemetry := {
		"boulder_init": boulder_init,
		"fern_init": fern_init,
		"fps": 60,
		"frames": frames,
		"params": params_dict,
		"physics_engine": physics_engine_name,
	}

	var summary := {
		"boulders_displaced_gt_015m": displaced_gt_015,
		"end_z_m": r4(end_z),
		"fern_recovery_ratio": r4(fern_recovery_ratio),
		"fps": 60,
		"frame_count": frames.size(),
		"incline_climb_speed_ms": r4(climb_spd),
		"max_boulder_vel": r4(max_boulder_vel_seen),
		"max_creek_peak_h": r4(max_creek_peak_h),
		"max_creek_wake_rms": r4(max_creek_wake_rms),
		"max_fern_bend_deg": r4(max_fern_bend_seen),
		"max_tilt_deg": r4(max_tilt_deg),
		"mean_comp": r4(mean_comp),
		"min_chassis_clearance_m": r4(min_chassis_clearance),
		"nan_count": nan_count,
		"params": params_dict,
		"physics_engine": physics_engine_name,
		"rock_impact_count": rock_impact_count,
		"std_comp": r4(std_comp),
		"tire_force_pearson_r": r4(tire_r),
		"torque_yaw_rate_rad_s": r4(torque_yaw_rate_rad_s),
	}

	var f_tel := FileAccess.open(out_dir.path_join("telemetry.json"), FileAccess.WRITE)
	f_tel.store_string(JSON.stringify(telemetry, "", true, false) + "\n")
	f_tel.close()

	var f_sum := FileAccess.open(out_dir.path_join("summary.json"), FileAccess.WRITE)
	f_sum.store_string(JSON.stringify(summary, "  ", true, false) + "\n")
	f_sum.close()


func _physics_process(_delta: float) -> bool:
	if in_dir == "" or out_dir == "":
		quit(2)
		return true

	var space_state: PhysicsDirectSpaceState3D = root.find_world_3d().direct_space_state
	var t: float = float(tick) * DT

	# Record settled boulder positions at tick 12 (0.2s, before truck reaches creek)
	if tick == 12:
		for i in range(boulders.size()):
			boulder_settled_pos[i] = boulders[i].global_position

	# Main truck steering: deterministic S-weave + gentle corridor centering
	var ch_pos: Vector3 = chassis.global_position
	var ch_fwd: Vector3 = chassis.global_transform.basis.z.normalized()
	var heading_err: float = atan2(ch_fwd.x, maxf(ch_fwd.z, 0.2))
	var weave: float = param_steer_amp * sin(1.25 * t + 0.35)
	var center_corr: float = clampf(-0.075 * ch_pos.x - 0.35 * heading_err, -0.22, 0.22)
	var steer_rad: float = clampf(weave + center_corr, -0.32, 0.32)

	# Main truck 4-wheel independent electric motor torques (speed-governed + torque vectoring)
	var v_fwd: float = chassis.linear_velocity.dot(ch_fwd)
	var v_target: float = 8.4 * param_throttle
	var base_torque: float = clampf((v_target - v_fwd) * 980.0 + 1650.0 * param_throttle, -600.0, 3200.0)
	var main_torques: Array[float] = []
	for i in range(4):
		var tv_scale: float = 1.0 + 0.14 * WHEEL_SIDE[i] * steer_rad
		main_torques.append(base_torque * tv_scale)

	var main_step: Dictionary = _step_vehicle(
		chassis, space_state, wheel_omega, wheel_prev_comp, wheel_spin, steer_rad, main_torques, true
	)
	var wheel_positions: Array[Vector3] = main_step["wheel_positions"]

	# Twin independent-torque differential yaw verification probe on flat pad at x = 120m
	if tick < PROBE_SETTLE_TICKS + PROBE_RUN_TICKS:
		var probe_torques: Array[float] = [0.0, 0.0, 0.0, 0.0]
		if tick >= PROBE_SETTLE_TICKS:
			# Asymmetric left = +1.0, right = -0.4 independent motor torque (Rivian quad-motor wheel torque)
			var t_peak: float = 3600.0
			probe_torques = [t_peak * 1.0, t_peak * -0.4, t_peak * 1.0, t_peak * -0.4]
		_step_vehicle(probe_chassis, space_state, probe_omega, probe_prev_comp, wheel_spin, 0.0, probe_torques, false)
		var pfwd: Vector3 = probe_chassis.global_transform.basis.z.normalized()
		var pyaw: float = atan2(pfwd.x, pfwd.z)
		if tick == PROBE_SETTLE_TICKS:
			probe_yaw_start = pyaw
		elif tick > PROBE_SETTLE_TICKS:
			probe_yaw_accum += probe_chassis.angular_velocity.y
			probe_yaw_samples += 1
			if tick == PROBE_SETTLE_TICKS + PROBE_RUN_TICKS - 1:
				probe_yaw_end = pyaw
				torque_yaw_rate_rad_s = probe_yaw_accum / float(maxi(1, probe_yaw_samples))
	elif tick == PROBE_SETTLE_TICKS + PROBE_RUN_TICKS:
		probe_chassis.freeze = true

	# Wheel-boulder contact impulses + boulder water damping/splashes
	_interact_wheels_with_boulders(wheel_positions)

	# Step coupled shallow-water wave heightfield & riverbank fern trample field
	var water_res: Array = _step_water()
	var wake_rms: float = water_res[0]
	var peak_h: float = water_res[1]
	var wake_ripples: Array = water_res[2]

	var fern_res: Array = _step_ferns(wheel_positions)
	var cur_max_fern: float = fern_res[0]
	var fern_bends: Array = fern_res[1]

	# Clearance & tilt telemetry
	_compute_clearance_and_tilt()

	# Boulders state & rock impact detection
	var boulder_states: Array = []
	var frame_impacts: Array = []
	for i in range(boulders.size()):
		var b: RigidBody3D = boulders[i]
		var bp: Vector3 = b.global_position
		var bq: Quaternion = b.global_transform.basis.get_rotation_quaternion().normalized()
		if bq.w < 0.0:
			bq = -bq
		var bv: Vector3 = b.linear_velocity
		var bspd: float = bv.length()
		if tick > 5 and bspd > max_boulder_vel_seen:
			max_boulder_vel_seen = bspd
		var dv: float = (bv - prev_boulder_vel[i]).length()
		if tick > 5 and dv > 0.6:
			var intensity: float = clampf(dv / 6.0, 0.1, 1.0)
			frame_impacts.append({
				"intensity": r4(intensity),
				"t": r4(t),
				"x": r4(bp.x),
				"y": r4(bp.y),
				"z": r4(bp.z),
			})
			rock_impact_count += 1
		prev_boulder_vel[i] = bv
		boulder_states.append([r4(bp.x), r4(bp.y), r4(bp.z), r4(bq.x), r4(bq.y), r4(bq.z), r4(bq.w)])

	# Chassis pose & velocity
	var cq: Quaternion = chassis.global_transform.basis.get_rotation_quaternion().normalized()
	if cq.w < 0.0:
		cq = -cq
	var cv: Vector3 = chassis.linear_velocity
	var spd_ms: float = cv.length()
	if ch_pos.z > param_creek_z_end:
		incline_speed_sum += spd_ms
		incline_speed_count += 1

	frames.append({
		"boulders": boulder_states,
		"chassis_pos": [r4(ch_pos.x), r4(ch_pos.y), r4(ch_pos.z)],
		"chassis_rot_quat": [r4(cq.x), r4(cq.y), r4(cq.z), r4(cq.w)],
		"chassis_vel": [r4(cv.x), r4(cv.y), r4(cv.z)],
		"creek_peak_h": r4(peak_h),
		"creek_wake_rms": r4(wake_rms),
		"fern_bends": fern_bends,
		"max_fern_bend_deg": r4(cur_max_fern),
		"rock_impacts": frame_impacts,
		"speed_ms": r4(spd_ms),
		"t": r4(t),
		"wake_ripples": wake_ripples,
		"wheels": main_step["wheels"],
	})

	tick += 1
	if tick >= total_ticks:
		_write_outputs()
		quit(0)
		return true
	return false
