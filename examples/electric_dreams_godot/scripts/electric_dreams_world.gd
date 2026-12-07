extends Node3D

# Electric Dreams OSS — Full Interactive Real-Time Tech Demo (Godot 4.7.2 Forward+ Metal + Jolt Physics)
# Integrates all 5 UE 5.2 Electric Dreams pillars using free OSS:
#   1. Substrate Black Opal v2 (3-slab Snell parallax crystals + Beer-Lambert coat + C1 dust/mud streaks)
#   2. Jolt 4-Wheel Independent-Torque Off-Road Truck + Suspension + Tire Squish + Tumbling Creek Boulders
#   3. Interactive Creek Water Wake/Caustics + Root-Pivoted Deformable Ferns
#   4. Spatial-Communicating Deterministic PCG (Assembly shift re-carves creek & path + Hero Core reveal)
#   5. Real-Time Procedural AudioStreamGenerator (4-motor RPM harmonic whine + creek splash + jungle wind)

const HERO_HALF_M: float = 55.0
const WORLD_HALF_M: float = 280.0
const WATER_Y: float = -0.35
const WHEEL_RADIUS: float = 0.44
const SUSP_REST: float = 0.56
const SUSP_K: float = 46000.0
const SUSP_C: float = 5200.0

# Interactive Demo State
var pcg_seed: int = 42
var assembly_x: float = 4.2
var assembly_z: float = 34.0
var assembly_radius: float = 7.2
var rockslide_bias: float = 0.35
var tree_density: float = 1.0
var cliff_density: float = 1.0
var show_pcg_layer: bool = true
var auto_drive: bool = true
var cam_mode: int = 0  # 0=Chase, 1=Opal Macro, 2=PCG Artist, 3=Scale Reveal

# Scene Nodes
var terrain_body: StaticBody3D
var terrain_mesh_inst: MeshInstance3D
var terrain_col: CollisionShape3D
var water_inst: MeshInstance3D
var water_mat: ShaderMaterial
var fern_mat: ShaderMaterial
var opal_mat: ShaderMaterial

var truck: RigidBody3D
var wheel_nodes: Array[Node3D] = []
var wheel_spins: Array[Node3D] = []
var wheel_offsets: Array[Vector3] = [
	Vector3(-0.92, -0.18,  1.66), # FL
	Vector3( 0.92, -0.18,  1.66), # FR
	Vector3(-0.92, -0.18, -1.52), # RL
	Vector3( 0.92, -0.18, -1.52), # RR
]
var wheel_comp: Array[float] = [0.3, 0.3, 0.3, 0.3]
var wheel_squish: Array[float] = [0.0, 0.0, 0.0, 0.0]
var wheel_spin_ang: Array[float] = [0.0, 0.0, 0.0, 0.0]
var wheel_submersion: float = 0.0
var truck_rpm: float = 900.0

var boulders: Array[RigidBody3D] = []
var boulder_init_pos: Array[Vector3] = []
var hero_group: Node3D
var pcg_group: Node3D
var assembly_node: Node3D
var birds_node: Node3D
var cam: Camera3D
var hud_layer: CanvasLayer
var hud_panel: PanelContainer
var telemetry_label: Label

# Real-time Procedural AudioStreamGenerator (MetaSounds-style DSP)
var audio_player: AudioStreamPlayer
var audio_playback: AudioStreamGeneratorPlayback
var audio_phase_motor: float = 0.0
var audio_phase_h2: float = 0.0
var audio_phase_bird: float = 0.0
var audio_rng: RandomNumberGenerator = RandomNumberGenerator.new()
var sim_time: float = 0.0


func _ready() -> void:
	audio_rng.seed = 4242
	_setup_environment_and_lighting()
	_setup_shaders()
	hero_group = Node3D.new()
	hero_group.name = "HeroCore100m"
	add_child(hero_group)
	pcg_group = Node3D.new()
	pcg_group.name = "ProceduralPCGWorld"
	add_child(pcg_group)
	birds_node = Node3D.new()
	birds_node.name = "AmbientBirds"
	add_child(birds_node)

	_build_terrain_and_water()
	_build_fallen_tree_portal()
	_build_rivian_truck()
	_spawn_jolt_creek_boulders()
	_rebuild_pcg_world()
	_setup_camera()
	_setup_procedural_audio()
	_setup_hud()


# --- Analytical Spatial-Communicating Canyon Heightfield ------------------------------------------

func _hash2(ix: int, iz: int, s: int) -> float:
	var n: int = ix * 374761393 + iz * 668265263 + s * 1442695041
	n = (n ^ (n >> 13)) * 1274126177
	n = n ^ (n >> 16)
	return float(n & 0x7fffffff) / 2147483647.0


func _vnoise(x: float, z: float, s: int) -> float:
	var ix: int = int(floor(x))
	var iz: int = int(floor(z))
	var fx: float = x - float(ix)
	var fz: float = z - float(iz)
	var ux: float = fx * fx * (3.0 - 2.0 * fx)
	var uz: float = fz * fz * (3.0 - 2.0 * fz)
	var a: float = _hash2(ix, iz, s)
	var b: float = _hash2(ix + 1, iz, s)
	var c: float = _hash2(ix, iz + 1, s)
	var d: float = _hash2(ix + 1, iz + 1, s)
	return lerp(lerp(a, b, ux), lerp(c, d, ux), uz)


func creek_center_x(z: float) -> float:
	# Base meandering jungle creek + C2 Gaussian spatial communication with movable PCG Assembly!
	var base_x: float = 2.6 * sin(z * 0.055) + 1.1 * cos(z * 0.11)
	var dz: float = z - assembly_z
	var influence: float = exp(-(dz * dz) / (2.0 * assembly_radius * assembly_radius))
	# Assembly pushes the carved creek bed smoothly away so player path stays clear!
	var push_dir: float = -1.0 if assembly_x >= base_x else 1.0
	var proximity: float = clampf(1.0 - absf(assembly_x - base_x) / (assembly_radius * 2.2), 0.0, 1.0)
	return base_x + push_dir * (4.8 * proximity + 1.8) * influence


func terrain_height(x: float, z: float) -> float:
	var cx: float = creek_center_x(z)
	var dx: float = x - cx
	var valley: float = clampf((absf(dx) - 5.2) * 0.19, 0.0, 22.0)
	valley = valley * valley * 0.12 + valley * 0.42
	# Carved creek channel
	var creek_carve: float = -0.82 * exp(-(dx * dx) / 14.5)
	# Organic canyon undulations + cobble roughness
	var n1: float = (_vnoise(x * 0.06, z * 0.06, pcg_seed) - 0.5) * 1.4
	var n2: float = (_vnoise(x * 0.24, z * 0.24, pcg_seed + 17) - 0.5) * 0.26
	# Gentle rocky climb beyond creek clearing
	var climb: float = clampf((z - 38.0) * 0.08, 0.0, 5.0)
	return valley + creek_carve + n1 * clampf(absf(dx) / 9.0, 0.25, 1.0) + n2 + climb


# --- Environment, Lighting & Shaders --------------------------------------------------------------

func _setup_environment_and_lighting() -> void:
	var env := Environment.new()
	var sky := Sky.new()
	var sky_mat := ProceduralSkyMaterial.new()
	sky_mat.sky_top_color = Color(0.24, 0.44, 0.72)
	sky_mat.sky_horizon_color = Color(0.68, 0.78, 0.82)
	sky_mat.ground_bottom_color = Color(0.05, 0.08, 0.05)
	sky_mat.ground_horizon_color = Color(0.18, 0.26, 0.16)
	sky_mat.sun_angle_max = 18.0
	sky.sky_material = sky_mat
	env.sky = sky
	env.background_mode = Environment.BG_SKY
	env.tonemap_mode = Environment.TONE_MAPPER_ACES
	env.tonemap_exposure = 1.05
	env.ambient_light_source = Environment.AMBIENT_SOURCE_SKY
	env.ambient_light_sky_contribution = 0.65
	env.fog_enabled = true
	env.fog_light_color = Color(0.56, 0.68, 0.64)
	env.fog_density = 0.0045
	env.volumetric_fog_enabled = true
	env.volumetric_fog_density = 0.014
	env.volumetric_fog_albedo = Color(0.86, 0.94, 0.86)
	env.volumetric_fog_anisotropy = 0.72
	env.sdfgi_enabled = true
	env.glow_enabled = true
	env.glow_intensity = 0.35
	env.glow_bloom = 0.12

	var we := WorldEnvironment.new()
	we.environment = env
	add_child(we)

	var sun := DirectionalLight3D.new()
	sun.name = "JungleSun"
	sun.light_color = Color(1.0, 0.93, 0.80)
	sun.light_energy = 2.6
	sun.shadow_enabled = true
	sun.directional_shadow_max_distance = 180.0
	sun.rotation_degrees = Vector3(-42.0, 128.0, 0.0)
	add_child(sun)


func _setup_shaders() -> void:
	opal_mat = ShaderMaterial.new()
	opal_mat.shader = load("res://shaders/substrate_opal.gdshader")
	opal_mat.set_shader_parameter("opal_blend", 0.0) # Starts in Rivian Teal, switchable live!
	opal_mat.set_shader_parameter("dust_amount", 0.35)
	opal_mat.set_shader_parameter("mud_streak_amount", 0.72)

	water_mat = ShaderMaterial.new()
	water_mat.shader = load("res://shaders/creek_water_caustics.gdshader")

	fern_mat = ShaderMaterial.new()
	fern_mat.shader = load("res://shaders/foliage_trample.gdshader")


func _make_std_mat(col: Color, rough: float = 0.75, metal: float = 0.0, em: Color = Color(0, 0, 0), em_e: float = 0.0) -> StandardMaterial3D:
	var m := StandardMaterial3D.new()
	m.albedo_color = col
	m.roughness = rough
	m.metallic = metal
	if em_e > 0.0:
		m.emission_enabled = true
		m.emission = em
		m.emission_energy_multiplier = em_e
	return m


# --- Terrain Mesh & Interactive Creek Water -------------------------------------------------------

func _build_terrain_and_water() -> void:
	terrain_body = StaticBody3D.new()
	terrain_body.name = "CanyonTerrain"
	add_child(terrain_body)
	terrain_mesh_inst = MeshInstance3D.new()
	terrain_body.add_child(terrain_mesh_inst)
	terrain_col = CollisionShape3D.new()
	terrain_body.add_child(terrain_col)

	water_inst = MeshInstance3D.new()
	water_inst.name = "InteractiveCreekWater"
	var wp := PlaneMesh.new()
	wp.size = Vector2(56.0, 140.0)
	wp.subdivide_width = 48
	wp.subdivide_depth = 84
	water_inst.mesh = wp
	water_inst.material_override = water_mat
	water_inst.position = Vector3(0.0, WATER_Y, 35.0)
	add_child(water_inst)

	_regenerate_terrain_geometry()


func _regenerate_terrain_geometry() -> void:
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var nx: int = 56
	var nz: int = 72
	var x0: float = -48.0
	var x1: float = 48.0
	var z0: float = -16.0
	var z1: float = 112.0

	var grid_v: Array[Vector3] = []
	var grid_c: Array[Color] = []
	grid_v.resize((nx + 1) * (nz + 1))
	grid_c.resize((nx + 1) * (nz + 1))

	for iz in range(nz + 1):
		var z: float = lerp(z0, z1, float(iz) / float(nz))
		for ix in range(nx + 1):
			var x: float = lerp(x0, x1, float(ix) / float(nx))
			var y: float = terrain_height(x, z)
			var idx: int = iz * (nx + 1) + ix
			grid_v[idx] = Vector3(x, y, z)
			# Vertex-color blend: wet dark basalt bed -> muddy bank -> mossy green jungle floor
			var col: Color
			if y < WATER_Y + 0.16:
				col = Color(0.055, 0.058, 0.052)
			elif y < 0.75:
				col = Color(0.11, 0.10, 0.075).lerp(Color(0.08, 0.15, 0.055), clampf((y - 0.0) / 0.75, 0.0, 1.0))
			else:
				col = Color(0.08, 0.16, 0.055).lerp(Color(0.14, 0.13, 0.11), clampf((y - 2.2) / 5.5, 0.0, 1.0))
			grid_c[idx] = col

	var faces := PackedVector3Array()
	faces.resize(nx * nz * 6)
	var fi: int = 0
	for iz in range(nz):
		for ix in range(nx):
			var i00: int = iz * (nx + 1) + ix
			var i10: int = i00 + 1
			var i01: int = i00 + (nx + 1)
			var i11: int = i01 + 1
			for tri_idx in [i00, i10, i11, i00, i11, i01]:
				st.set_color(grid_c[tri_idx])
				st.add_vertex(grid_v[tri_idx])
				faces[fi] = grid_v[tri_idx]
				fi += 1

	st.generate_normals()
	var arr_mesh := st.commit()
	var tmat := StandardMaterial3D.new()
	tmat.vertex_color_use_as_albedo = true
	tmat.roughness = 0.84
	arr_mesh.surface_set_material(0, tmat)
	terrain_mesh_inst.mesh = arr_mesh

	var shape := ConcavePolygonShape3D.new()
	shape.set_faces(faces)
	terrain_col.shape = shape


# --- Fallen-Tree Portal (Handcrafted Hero Core -> PCG Boundary) -----------------------------------

func _build_fallen_tree_portal() -> void:
	var portal := Node3D.new()
	portal.name = "FallenTreePortal"
	var z_p: float = 24.0
	var cx: float = creek_center_x(z_p)
	portal.position = Vector3(cx, 2.85, z_p)
	hero_group.add_child(portal)

	var bark_mat := _make_std_mat(Color(0.13, 0.10, 0.07), 0.90)
	var moss_mat := _make_std_mat(Color(0.07, 0.19, 0.045), 0.85)
	var log_mesh := CylinderMesh.new()
	log_mesh.top_radius = 0.58
	log_mesh.bottom_radius = 0.78
	log_mesh.height = 17.5
	var log_inst := MeshInstance3D.new()
	log_inst.mesh = log_mesh
	log_inst.material_override = bark_mat
	log_inst.rotation_degrees = Vector3(0.0, 8.0, 93.0)
	portal.add_child(log_inst)

	# Hanging vines & moss cap along fallen tree
	for k in range(14):
		var v := MeshInstance3D.new()
		var cm := CylinderMesh.new()
		cm.top_radius = 0.04
		cm.bottom_radius = 0.015
		cm.height = 1.4 + 0.5 * sin(float(k) * 1.9)
		v.mesh = cm
		v.material_override = moss_mat
		v.position = Vector3(lerp(-6.2, 6.2, float(k) / 13.0), -0.95, 0.2 * sin(float(k)))
		portal.add_child(v)


# --- Sculpted Playable Jolt Rivian R1T Off-Road Truck ---------------------------------------------

func _add_box_part(parent: Node3D, sz: Vector3, pos: Vector3, mat: Material, rot_deg: Vector3 = Vector3.ZERO) -> MeshInstance3D:
	var mi := MeshInstance3D.new()
	var bm := BoxMesh.new()
	bm.size = sz
	mi.mesh = bm
	mi.material_override = mat
	mi.position = pos
	mi.rotation_degrees = rot_deg
	parent.add_child(mi)
	return mi


func _build_rivian_truck() -> void:
	truck = RigidBody3D.new()
	truck.name = "RivianR1T"
	truck.mass = 3100.0
	truck.linear_damp = 0.18
	truck.angular_damp = 1.6
	truck.center_of_mass_mode = RigidBody3D.CENTER_OF_MASS_MODE_CUSTOM
	truck.center_of_mass = Vector3(0.0, -0.25, 0.1)

	var col := CollisionShape3D.new()
	var cbox := BoxShape3D.new()
	cbox.size = Vector3(1.94, 0.88, 4.95)
	col.shape = cbox
	col.position = Vector3(0.0, 0.28, 0.05)
	truck.add_child(col)

	var clad := _make_std_mat(Color(0.025, 0.026, 0.03), 0.65)
	var glass := _make_std_mat(Color(0.02, 0.03, 0.04), 0.04, 0.15)
	var led_f := _make_std_mat(Color(1, 1, 1), 0.1, 0.0, Color(0.95, 0.98, 1.0), 4.5)
	var led_r := _make_std_mat(Color(0.9, 0.04, 0.02), 0.1, 0.0, Color(1.0, 0.06, 0.02), 4.0)
	var tire_m := _make_std_mat(Color(0.025, 0.025, 0.026), 0.86)
	var rim_m := _make_std_mat(Color(0.05, 0.055, 0.06), 0.28, 0.85)
	var cal_m := _make_std_mat(Color(0.92, 0.66, 0.02), 0.28, 0.2)

	# Sculpted R1T Lower Body + Crew Cab + Bed + Bumpers + LED Lightbars
	_add_box_part(truck, Vector3(1.92, 0.72, 5.02), Vector3(0.0, 0.28, 0.06), opal_mat)
	_add_box_part(truck, Vector3(1.66, 0.62, 1.82), Vector3(0.0, 0.92, 0.22), opal_mat)
	_add_box_part(truck, Vector3(1.68, 0.44, 1.56), Vector3(0.0, 0.92, 0.24), glass)
	_add_box_part(truck, Vector3(1.48, 0.12, 1.62), Vector3(0.0, 0.62, -1.58), clad)
	_add_box_part(truck, Vector3(1.94, 0.26, 0.30), Vector3(0.0, 0.05, 2.52), clad)
	_add_box_part(truck, Vector3(1.94, 0.24, 0.26), Vector3(0.0, 0.06, -2.44), clad)
	_add_box_part(truck, Vector3(1.36, 0.05, 0.92), Vector3(0.0, 1.28, 0.18), clad)
	_add_box_part(truck, Vector3(1.76, 0.05, 0.06), Vector3(0.0, 0.40, 2.58), led_f)
	_add_box_part(truck, Vector3(0.12, 0.20, 0.06), Vector3(-0.62, 0.38, 2.58), led_f)
	_add_box_part(truck, Vector3(0.12, 0.20, 0.06), Vector3( 0.62, 0.38, 2.58), led_f)
	_add_box_part(truck, Vector3(1.80, 0.06, 0.06), Vector3(0.0, 0.48, -2.46), led_r)

	# 4 Independently Articulated Off-Road Wheels
	for i in range(4):
		var wn := Node3D.new()
		wn.position = wheel_offsets[i]
		truck.add_child(wn)
		var spin := Node3D.new()
		wn.add_child(spin)
		var tm := CylinderMesh.new()
		tm.top_radius = WHEEL_RADIUS
		tm.bottom_radius = WHEEL_RADIUS
		tm.height = 0.29
		var ti := MeshInstance3D.new()
		ti.mesh = tm
		ti.material_override = tire_m
		ti.rotation_degrees = Vector3(0.0, 0.0, 90.0)
		spin.add_child(ti)
		var rm := CylinderMesh.new()
		rm.top_radius = WHEEL_RADIUS * 0.56
		rm.bottom_radius = WHEEL_RADIUS * 0.56
		rm.height = 0.305
		var ri := MeshInstance3D.new()
		ri.mesh = rm
		ri.material_override = rim_m
		ri.rotation_degrees = Vector3(0.0, 0.0, 90.0)
		spin.add_child(ri)
		var side_s: float = 1.0 if wheel_offsets[i].x > 0.0 else -1.0
		_add_box_part(wn, Vector3(0.08, 0.16, 0.13), Vector3(side_s * 0.11, 0.04, -0.14), cal_m)
		wheel_nodes.append(wn)
		wheel_spins.append(spin)

	var start_x: float = creek_center_x(0.0)
	var start_y: float = terrain_height(start_x, 0.0) + 1.05
	truck.position = Vector3(start_x, start_y, 0.0)
	add_child(truck)


func _spawn_jolt_creek_boulders() -> void:
	var rng := RandomNumberGenerator.new()
	rng.seed = pcg_seed + 101
	var rmat := _make_std_mat(Color(0.11, 0.115, 0.095), 0.78)
	for i in range(36):
		var z: float = rng.randf_range(5.0, 23.0)
		var cx: float = creek_center_x(z)
		var x: float = cx + rng.randf_range(-2.3, 2.3)
		var rad: float = rng.randf_range(0.16, 0.34)
		var y: float = terrain_height(x, z) + rad + 0.06
		var rb := RigidBody3D.new()
		rb.mass = 24.0 + rad * 180.0
		rb.position = Vector3(x, y, z)
		var cs := CollisionShape3D.new()
		var sp := SphereShape3D.new()
		sp.radius = rad
		cs.shape = sp
		rb.add_child(cs)
		var mi := MeshInstance3D.new()
		var sm := SphereMesh.new()
		sm.radius = rad
		sm.height = rad * 1.65
		sm.radial_segments = 10
		sm.rings = 6
		mi.mesh = sm
		mi.material_override = rmat
		rb.add_child(mi)
		hero_group.add_child(rb)
		boulders.append(rb)
		boulder_init_pos.append(rb.position)


# --- Deterministic Spatial-Communicating PCG World Builder ----------------------------------------

func _rebuild_pcg_world() -> void:
	for c in pcg_group.get_children():
		c.queue_free()

	_regenerate_terrain_geometry()

	var rng := RandomNumberGenerator.new()
	rng.seed = pcg_seed

	# 1. Movable PCG Boulder/Cliff/Tree Assembly (visible artist handle!)
	assembly_node = Node3D.new()
	assembly_node.name = "BP_PCG_LargeAssembly"
	var ay: float = terrain_height(assembly_x, assembly_z)
	assembly_node.position = Vector3(assembly_x, ay, assembly_z)
	pcg_group.add_child(assembly_node)

	var cliff_mat := _make_std_mat(Color(0.16, 0.155, 0.13), 0.88)
	var moss_top := _make_std_mat(Color(0.08, 0.21, 0.055), 0.82)
	var handle_mat := _make_std_mat(Color(0.12, 0.85, 0.95), 0.2, 0.0, Color(0.15, 0.90, 1.0), 1.8)
	# Layered mossy boulder cluster forming the movable assembly
	for k in range(5):
		var bx: float = (float(k) - 2.0) * 1.35
		var bz: float = sin(float(k) * 1.7) * 1.6
		var bh: float = 2.6 + (2.4 if k == 2 else 0.7 * float(k % 2))
		_add_box_part(assembly_node, Vector3(2.8, bh, 2.6), Vector3(bx, bh * 0.45, bz), cliff_mat, Vector3(4.0 * k, 18.0 * k, 0.0))
		_add_box_part(assembly_node, Vector3(2.5, 0.45, 2.3), Vector3(bx, bh * 0.92, bz), moss_top)
	# Subtle translucent cyan artist ring marking the PCG Assembly spatial influence
	var ring := MeshInstance3D.new()
	var tm := TorusMesh.new()
	tm.inner_radius = assembly_radius * 0.88
	tm.outer_radius = assembly_radius * 0.92
	ring.mesh = tm
	ring.material_override = handle_mat
	ring.position = Vector3(0.0, 0.35, 0.0)
	assembly_node.add_child(ring)

	# Rockslide talus boulders steered downslope by artist `rockslide_bias` handle!
	for r_i in range(10):
		var rx: float = rockslide_bias * 4.5 + rng.randf_range(-2.2, 2.2)
		var rz: float = rng.randf_range(-3.5, 3.5)
		var rrad: float = rng.randf_range(0.35, 0.85)
		var wpos := Vector3(assembly_x + rx, 0.0, assembly_z + rz)
		var wy: float = terrain_height(wpos.x, wpos.z) - ay + rrad * 0.45
		_add_box_part(assembly_node, Vector3(rrad * 1.7, rrad * 1.2, rrad * 1.5), Vector3(rx, wy, rz), cliff_mat, Vector3(15 * r_i, 37 * r_i, 12 * r_i))

	# 2. Towering Layered Mossy Limestone Karst Spires (matching act4_scale_reveal.jpg!)
	var n_spires: int = int(round(54.0 * cliff_density))
	var spire_mm := MultiMesh.new()
	spire_mm.transform_format = MultiMesh.TRANSFORM_3D
	var spire_mesh := CylinderMesh.new()
	spire_mesh.top_radius = 4.2
	spire_mesh.bottom_radius = 6.8
	spire_mesh.height = 1.0
	spire_mesh.radial_segments = 9
	spire_mm.mesh = spire_mesh
	var spire_xforms: Array[Transform3D] = []
	for i in range(n_spires * 2):
		if spire_xforms.size() >= n_spires:
			break
		var sx: float = rng.randf_range(-190.0, 190.0)
		var sz: float = rng.randf_range(-80.0, 220.0)
		var cx: float = creek_center_x(sz)
		if absf(sx - cx) < 18.0 and sz > -15.0 and sz < 95.0:
			continue
		if Vector2(sx - assembly_x, sz - assembly_z).length() < assembly_radius + 8.0:
			continue
		var h: float = rng.randf_range(22.0, 58.0)
		var rad_s: float = rng.randf_range(0.85, 2.2)
		var sy: float = terrain_height(sx, sz) + h * 0.42
		var t := Transform3D(Basis().rotated(Vector3.UP, rng.randf() * TAU).scaled(Vector3(rad_s, h, rad_s)), Vector3(sx, sy, sz))
		spire_xforms.append(t)
	spire_mm.instance_count = spire_xforms.size()
	for i in range(spire_xforms.size()):
		spire_mm.set_instance_transform(i, spire_xforms[i])
	var spire_inst := MultiMeshInstance3D.new()
	spire_inst.multimesh = spire_mm
	spire_inst.material_override = cliff_mat
	pcg_group.add_child(spire_inst)

	# 3. Instanced Canopy Jungle Trees (strictly excluding drivable corridor & assembly!)
	var n_trees: int = int(round(220.0 * tree_density))
	var trunk_mm := MultiMesh.new()
	trunk_mm.transform_format = MultiMesh.TRANSFORM_3D
	var trunk_m := CylinderMesh.new()
	trunk_m.top_radius = 0.20
	trunk_m.bottom_radius = 0.34
	trunk_m.height = 1.0
	trunk_mm.mesh = trunk_m

	var crown_mm := MultiMesh.new()
	crown_mm.transform_format = MultiMesh.TRANSFORM_3D
	var crown_m := SphereMesh.new()
	crown_m.radius = 2.8
	crown_m.height = 3.2
	crown_m.radial_segments = 10
	crown_m.rings = 6
	crown_mm.mesh = crown_m

	var t_xforms: Array[Transform3D] = []
	var c_xforms: Array[Transform3D] = []
	for i in range(n_trees * 3):
		if t_xforms.size() >= n_trees:
			break
		var tx: float = rng.randf_range(-140.0, 140.0)
		var tz: float = rng.randf_range(-40.0, 180.0)
		var cx: float = creek_center_x(tz)
		if absf(tx - cx) < 6.8:
			continue
		if Vector2(tx - assembly_x, tz - assembly_z).length() < assembly_radius + 1.5:
			continue
		var ty: float = terrain_height(tx, tz)
		var th: float = rng.randf_range(7.0, 15.0)
		var sc: float = rng.randf_range(0.75, 1.45)
		t_xforms.append(Transform3D(Basis().scaled(Vector3(sc, th, sc)), Vector3(tx, ty + th * 0.48, tz)))
		c_xforms.append(Transform3D(Basis().scaled(Vector3(sc * 1.15, sc * 0.95, sc * 1.15)), Vector3(tx, ty + th * 0.92, tz)))

	trunk_mm.instance_count = t_xforms.size()
	crown_mm.instance_count = c_xforms.size()
	for i in range(t_xforms.size()):
		trunk_mm.set_instance_transform(i, t_xforms[i])
		crown_mm.set_instance_transform(i, c_xforms[i])

	var trunk_inst := MultiMeshInstance3D.new()
	trunk_inst.multimesh = trunk_mm
	trunk_inst.material_override = _make_std_mat(Color(0.12, 0.085, 0.055), 0.92)
	pcg_group.add_child(trunk_inst)

	var crown_inst := MultiMeshInstance3D.new()
	crown_inst.multimesh = crown_mm
	crown_inst.material_override = _make_std_mat(Color(0.075, 0.21, 0.052), 0.65)
	pcg_group.add_child(crown_inst)

	# 4. Deformable Riverbank Ferns (using live foliage_trample.gdshader!)
	var fern_mm := MultiMesh.new()
	fern_mm.transform_format = MultiMesh.TRANSFORM_3D
	var fm := PrismMesh.new()
	fm.size = Vector3(1.15, 1.25, 0.28)
	fern_mm.mesh = fm
	var f_xforms: Array[Transform3D] = []
	for i in range(180):
		var fz: float = rng.randf_range(-4.0, 68.0)
		var side: float = -1.0 if (i % 2 == 0) else 1.0
		var fx: float = creek_center_x(fz) + side * rng.randf_range(2.1, 6.4)
		var fy: float = terrain_height(fx, fz)
		var sc: float = rng.randf_range(0.65, 1.35)
		f_xforms.append(Transform3D(Basis().rotated(Vector3.UP, rng.randf() * TAU).scaled(Vector3(sc, sc, sc)), Vector3(fx, fy + 0.45 * sc, fz)))
	fern_mm.instance_count = f_xforms.size()
	for i in range(f_xforms.size()):
		fern_mm.set_instance_transform(i, f_xforms[i])
	var fern_inst := MultiMeshInstance3D.new()
	fern_inst.multimesh = fern_mm
	fern_inst.material_override = fern_mat
	pcg_group.add_child(fern_inst)

	# 5. Procedural Soaring Canyon Birds
	for c in birds_node.get_children():
		c.queue_free()
	var bmat := _make_std_mat(Color(0.05, 0.05, 0.06), 0.5)
	for b_i in range(12):
		var bird := _add_box_part(birds_node, Vector3(1.1, 0.08, 0.35), Vector3(cos(b_i) * 28.0, 18.0 + float(b_i % 4) * 4.0, 32.0 + sin(b_i) * 28.0), bmat)
		bird.set_meta("orbit_r", 22.0 + float(b_i) * 3.5)
		bird.set_meta("orbit_spd", 0.16 + float(b_i % 3) * 0.05)
		bird.set_meta("phase", float(b_i) * 0.7)

	pcg_group.visible = show_pcg_layer


# --- Fixed-Step 60 Hz Jolt Vehicle Physics + Coupled Creek/Fern/Audio Update ----------------------

func _physics_process(delta: float) -> void:
	sim_time += delta
	var throttle_in: float = 0.0
	var steer_in: float = 0.0
	if Input.is_key_pressed(KEY_W) or Input.is_key_pressed(KEY_UP):
		throttle_in += 1.0
		auto_drive = false
	if Input.is_key_pressed(KEY_S) or Input.is_key_pressed(KEY_DOWN):
		throttle_in -= 0.75
		auto_drive = false
	if Input.is_key_pressed(KEY_A) or Input.is_key_pressed(KEY_LEFT):
		steer_in += 1.0
	if Input.is_key_pressed(KEY_D) or Input.is_key_pressed(KEY_RIGHT):
		steer_in -= 1.0

	if auto_drive:
		# Smoothly steer along the dynamically carved creek/corridor centerline!
		var target_z: float = truck.global_position.z + 5.5
		var target_x: float = creek_center_x(target_z)
		var dx: float = target_x - truck.global_position.x
		var fwd_dir: Vector3 = truck.global_transform.basis.z
		var desired_dir: Vector3 = Vector3(dx, 0.0, 5.5).normalized()
		var cross_y: float = fwd_dir.cross(desired_dir).y
		steer_in = clampf(cross_y * 2.2, -0.55, 0.55)
		var cur_speed: float = truck.linear_velocity.length()
		throttle_in = 0.72 if cur_speed < 6.8 else 0.18
		if truck.global_position.z > 76.0:
			var sx: float = creek_center_x(0.0)
			truck.global_position = Vector3(sx, terrain_height(sx, 0.0) + 1.05, 0.0)
			truck.linear_velocity = Vector3.ZERO
			truck.angular_velocity = Vector3.ZERO
			truck.rotation = Vector3.ZERO

	var space := get_world_3d().direct_space_state
	var fwd: Vector3 = truck.global_transform.basis.z
	var right: Vector3 = truck.global_transform.basis.x
	var up: Vector3 = truck.global_transform.basis.y
	var sub_accum: float = 0.0

	for i in range(4):
		var mount_world: Vector3 = truck.to_global(wheel_offsets[i])
		var ray_end: Vector3 = mount_world - up * (SUSP_REST + WHEEL_RADIUS)
		var q := PhysicsRayQueryParameters3D.create(mount_world, ray_end)
		q.exclude = [truck.get_rid()]
		var hit := space.intersect_ray(q)
		var steer_rad: float = steer_in * 0.42 if i < 2 else 0.0
		var wheel_fwd: Vector3 = fwd.rotated(up, steer_rad).normalized()
		var wheel_right: Vector3 = right.rotated(up, steer_rad).normalized()

		if not hit.is_empty():
			var dist: float = mount_world.distance_to(hit["position"])
			var comp_len: float = clampf((SUSP_REST + WHEEL_RADIUS) - dist, 0.0, SUSP_REST)
			var comp_norm: float = comp_len / SUSP_REST
			var vel_at_w: Vector3 = truck.linear_velocity + truck.angular_velocity.cross(mount_world - truck.global_position)
			var v_up: float = vel_at_w.dot(up)
			var f_susp: float = maxf(0.0, comp_len * SUSP_K - v_up * SUSP_C)
			var f_drive: float = throttle_in * 4400.0
			var v_lat: float = vel_at_w.dot(wheel_right)
			var f_lat: float = clampf(-v_lat * 5200.0, -9000.0, 9000.0)
			var total_f: Vector3 = up * f_susp + wheel_fwd * f_drive + wheel_right * f_lat
			truck.apply_force(total_f, mount_world - truck.global_position)

			wheel_comp[i] = comp_norm
			wheel_squish[i] = clampf(f_susp / 22000.0, 0.0, 1.0) * 0.055
			wheel_nodes[i].position.y = wheel_offsets[i].y - (dist - WHEEL_RADIUS)
			wheel_nodes[i].rotation.y = steer_rad
			var v_fwd: float = vel_at_w.dot(wheel_fwd)
			wheel_spin_ang[i] += (v_fwd / WHEEL_RADIUS) * delta
			wheel_spins[i].rotation.x = wheel_spin_ang[i]
			# Radial tire compression visual squish
			wheel_spins[i].scale = Vector3(1.0 + wheel_squish[i] * 0.8, 1.0 - wheel_squish[i] * 1.4, 1.0 + wheel_squish[i] * 0.6)
			var wheel_bot: float = hit["position"].y
			sub_accum += clampf((WATER_Y - wheel_bot) / (WHEEL_RADIUS * 1.6), 0.0, 1.0)
		else:
			wheel_comp[i] = 0.0
			wheel_squish[i] = 0.0
			wheel_nodes[i].position.y = wheel_offsets[i].y - SUSP_REST

	wheel_submersion = sub_accum * 0.25
	if wheel_submersion > 0.05:
		truck.apply_central_force(-truck.linear_velocity * (950.0 * wheel_submersion))

	var speed: float = truck.linear_velocity.length()
	truck_rpm = clampf(850.0 + speed * 620.0 + absf(throttle_in) * 1400.0, 800.0, 7200.0)

	# Drive real-time interactive creek water wake + fern trample shader uniforms!
	water_mat.set_shader_parameter("wake_center", truck.global_position)
	water_mat.set_shader_parameter("wake_strength", clampf(wheel_submersion * (0.35 + speed * 0.22), 0.0, 1.5))
	fern_mat.set_shader_parameter("trample_pos", truck.global_position)
	fern_mat.set_shader_parameter("trample_vel", truck.linear_velocity)

	# Animate soaring procedural birds
	for b in birds_node.get_children():
		var r: float = b.get_meta("orbit_r")
		var sp: float = b.get_meta("orbit_spd")
		var ph: float = b.get_meta("phase")
		var ang: float = sim_time * sp + ph
		b.position.x = cos(ang) * r
		b.position.z = 35.0 + sin(ang) * r
		b.rotation.y = -ang


func _process(delta: float) -> void:
	_update_camera(delta)
	_pump_procedural_audio()
	_update_telemetry_hud()


func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed:
		match event.keycode:
			KEY_1: cam_mode = 0
			KEY_2: cam_mode = 1
			KEY_3: cam_mode = 2
			KEY_4: cam_mode = 3
			KEY_SPACE: auto_drive = not auto_drive
			KEY_H:
				if hud_panel:
					hud_panel.visible = not hud_panel.visible
			KEY_Q:
				assembly_x = clampf(assembly_x - 2.0, -8.0, 8.0)
				_rebuild_pcg_world()
			KEY_E:
				assembly_x = clampf(assembly_x + 2.0, -8.0, 8.0)
				_rebuild_pcg_world()


# --- Camera Modes (Chase / Opal Door Macro / PCG Artist / Scale Reveal) ---------------------------

func _setup_camera() -> void:
	cam = Camera3D.new()
	cam.fov = 52.0
	cam.far = 650.0
	add_child(cam)
	cam.current = true


func _update_camera(delta: float) -> void:
	var target_pos: Vector3
	var look_at_pos: Vector3
	match cam_mode:
		0: # Off-Road Chase Cam
			target_pos = truck.global_position - truck.global_transform.basis.z * 7.4 + Vector3(1.8, 2.8, 0.0)
			look_at_pos = truck.global_position + Vector3(0.0, 0.85, 2.2)
		1: # Substrate Black Opal + Dust Hero Door Macro
			target_pos = truck.to_global(Vector3(3.15, 0.85, 0.65))
			look_at_pos = truck.to_global(Vector3(0.92, 0.55, 0.55))
		2: # Spatial PCG Artist View (framed on movable assembly & carved creek)
			target_pos = Vector3(assembly_x - 12.5, terrain_height(assembly_x, assembly_z) + 11.0, assembly_z - 15.0)
			look_at_pos = Vector3(assembly_x * 0.4, terrain_height(0.0, assembly_z), assembly_z)
		3: # Karst Canyon Scale Reveal Orbit
			var a: float = sim_time * 0.14
			target_pos = Vector3(cos(a) * 62.0, 42.0, 36.0 + sin(a) * 62.0)
			look_at_pos = Vector3(0.0, 6.0, 32.0)
	cam.global_position = cam.global_position.lerp(target_pos, clampf(delta * 5.0, 0.0, 1.0))
	cam.look_at(look_at_pos, Vector3.UP)


# --- Real-Time Procedural AudioStreamGenerator (4-Motor + Creek + Jungle) -------------------------

func _setup_procedural_audio() -> void:
	audio_player = AudioStreamPlayer.new()
	var gen := AudioStreamGenerator.new()
	gen.mix_rate = 44100.0
	gen.buffer_length = 0.15
	audio_player.stream = gen
	audio_player.volume_db = -8.0
	add_child(audio_player)
	audio_player.play()
	audio_playback = audio_player.get_stream_playback() as AudioStreamGeneratorPlayback


func _pump_procedural_audio() -> void:
	if audio_playback == null:
		return
	var frames: int = audio_playback.get_frames_available()
	if frames <= 0:
		return
	var sr: float = 44100.0
	var f0: float = truck_rpm * 0.22
	var splash_g: float = 0.04 + wheel_submersion * 0.24
	for _i in range(frames):
		audio_phase_motor = fmod(audio_phase_motor + f0 / sr, 1.0)
		audio_phase_h2 = fmod(audio_phase_h2 + (2.0 * f0) / sr, 1.0)
		audio_phase_bird = fmod(audio_phase_bird + 1.0 / sr, 6.0)
		var motor: float = (sin(audio_phase_motor * TAU) * 0.16 + sin(audio_phase_h2 * TAU) * 0.06)
		var water: float = (audio_rng.randf() * 2.0 - 1.0) * splash_g
		var bird: float = 0.0
		if audio_phase_bird > 4.2 and audio_phase_bird < 4.45:
			var bt: float = (audio_phase_bird - 4.2) / 0.25
			bird = sin(bt * 420.0 * (1.0 + 0.6 * sin(bt * 12.0))) * sin(bt * PI) * 0.07
		var l: float = clampf(motor * 0.9 + water * 1.05 + bird * 1.2, -0.85, 0.85)
		var r: float = clampf(motor * 1.05 + water * 0.92 + bird * 0.35, -0.85, 0.85)
		audio_playback.push_frame(Vector2(l, r))


# --- Interactive Artist & Substrate Look-Dev HUD --------------------------------------------------

func _setup_hud() -> void:
	hud_layer = CanvasLayer.new()
	add_child(hud_layer)
	hud_panel = PanelContainer.new()
	hud_panel.position = Vector2(18, 18)
	hud_panel.custom_minimum_size = Vector2(345, 0)
	var sb := StyleBoxFlat.new()
	sb.bg_color = Color(0.05, 0.07, 0.09, 0.80)
	sb.corner_radius_top_left = 10
	sb.corner_radius_top_right = 10
	sb.corner_radius_bottom_left = 10
	sb.corner_radius_bottom_right = 10
	sb.content_margin_left = 14
	sb.content_margin_right = 14
	sb.content_margin_top = 12
	sb.content_margin_bottom = 12
	hud_panel.add_theme_stylebox_override("panel", sb)
	hud_layer.add_child(hud_panel)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 6)
	hud_panel.add_child(vbox)

	var title := Label.new()
	title.text = "ELECTRIC DREAMS OSS  (Godot 4.7 + Jolt)"
	vbox.add_child(title)

	var sub := Label.new()
	sub.text = "WASD Drive | Space Auto | 1-4 Cam | Q/E Move PCG | H HUD"
	sub.add_theme_font_size_override("font_size", 11)
	vbox.add_child(sub)

	# Substrate Material Presets
	var pbox := HBoxContainer.new()
	vbox.add_child(pbox)
	for spec in [["Teal Paint", 0.0, 0.15, 0.2], ["Black Opal", 1.0, 0.0, 0.0], ["Opal+Dust", 1.0, 0.55, 0.88]]:
		var btn := Button.new()
		btn.text = spec[0]
		btn.pressed.connect(func():
			opal_mat.set_shader_parameter("opal_blend", spec[1])
			opal_mat.set_shader_parameter("dust_amount", spec[2])
			opal_mat.set_shader_parameter("mud_streak_amount", spec[3])
		)
		pbox.add_child(btn)

	_add_slider(vbox, "Substrate Paint -> Black Opal", 0.0, 1.0, 0.0, func(v): opal_mat.set_shader_parameter("opal_blend", v))
	_add_slider(vbox, "Clearcoat Optical Depth", 0.08, 1.40, 0.30, func(v): opal_mat.set_shader_parameter("coat_depth", v))
	_add_slider(vbox, "Top-Layer Dust Veil", 0.0, 1.0, 0.35, func(v): opal_mat.set_shader_parameter("dust_amount", v))
	_add_slider(vbox, "Lower Mud Brush Streaks", 0.0, 1.0, 0.72, func(v): opal_mat.set_shader_parameter("mud_streak_amount", v))
	_add_slider(vbox, "PCG Assembly Shift X (Re-carves Creek)", -8.0, 8.0, assembly_x, func(v):
		assembly_x = v
		_rebuild_pcg_world()
	)
	_add_slider(vbox, "PCG Rockslide Handle", -1.0, 1.0, rockslide_bias, func(v):
		rockslide_bias = v
		_rebuild_pcg_world()
	)
	_add_slider(vbox, "PCG Tree Density", 0.2, 1.8, tree_density, func(v):
		tree_density = v
		_rebuild_pcg_world()
	)
	_add_slider(vbox, "PCG Karst Cliffs Density", 0.2, 1.8, cliff_density, func(v):
		cliff_density = v
		_rebuild_pcg_world()
	)

	var pcg_chk := CheckButton.new()
	pcg_chk.text = "Show Procedural PCG World (Off = Hero Core)"
	pcg_chk.button_pressed = true
	pcg_chk.toggled.connect(func(on):
		show_pcg_layer = on
		pcg_group.visible = on
	)
	vbox.add_child(pcg_chk)

	telemetry_label = Label.new()
	telemetry_label.add_theme_font_size_override("font_size", 11)
	vbox.add_child(telemetry_label)


func _add_slider(parent: VBoxContainer, label_txt: String, lo: float, hi: float, init_v: float, cb: Callable) -> void:
	var l := Label.new()
	l.text = label_txt
	l.add_theme_font_size_override("font_size", 11)
	parent.add_child(l)
	var s := HSlider.new()
	s.min_value = lo
	s.max_value = hi
	s.step = (hi - lo) / 40.0
	s.value = init_v
	s.value_changed.connect(cb)
	parent.add_child(s)


func _update_telemetry_hud() -> void:
	if telemetry_label == null:
		return
	var moved: int = 0
	for i in range(boulders.size()):
		if boulders[i].global_position.distance_to(boulder_init_pos[i]) > 0.15:
			moved += 1
	telemetry_label.text = "FPS: %d | Speed: %.1f m/s | RPM: %d\nSusp: [%.2f %.2f %.2f %.2f] | Squish: %.1f cm\nBoulders Tumbled: %d/36 | Creek Sub: %.0f%%" % [
		Engine.get_frames_per_second(),
		truck.linear_velocity.length(),
		int(truck_rpm),
		wheel_comp[0], wheel_comp[1], wheel_comp[2], wheel_comp[3],
		(wheel_squish[0] + wheel_squish[1]) * 50.0,
		moved,
		wheel_submersion * 100.0,
	]
