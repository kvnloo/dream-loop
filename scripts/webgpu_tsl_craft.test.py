"""Unit & sabotage tests for scripts/webgpu_tsl_craft.py and threejs.shader.webgpu_tsl_craft."""
from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "webgpu_tsl_craft.py"
IMPL = ROOT / "recipes" / "threejs" / "threejs.shader.webgpu_tsl_craft" / "impl" / "webgpu_tsl_craft.py"
COUPON = ROOT / "recipes" / "threejs" / "threejs.shader.webgpu_tsl_craft" / "fixtures" / "coupon" / "tsl_bundle.json"
T1 = ROOT / "recipes" / "threejs" / "threejs.shader.webgpu_tsl_craft" / "fixtures" / "heldout" / "t1" / "input" / "tsl_bundle.json"


def _load_impl():
    spec = importlib.util.spec_from_file_location("wtc_impl_test", IMPL)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class WebGpuTslCraftTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wtc = _load_impl()
        cls.base = json.loads(COUPON.read_text(encoding="utf-8"))
        cls.compute_bundle = json.loads(T1.read_text(encoding="utf-8"))

    def _error_codes(self, bundle: dict) -> set[str]:
        res = self.wtc.validate_tsl_bundle(bundle)
        return {f["code"] for f in res["report"]["findings"] if f["severity"] == "error"}

    def test_clean_coupon_and_compute_bundle_pass(self):
        r0 = self.wtc.validate_tsl_bundle(self.base)
        self.assertTrue(r0["report"]["ok"], r0["report"]["findings"])
        self.assertIn("from 'three/webgpu'", r0["header_js"])
        self.assertIn("uFresnelPower:", r0["header_js"])

        r1 = self.wtc.validate_tsl_bundle(self.compute_bundle)
        self.assertTrue(r1["report"]["ok"], r1["report"]["findings"])
        # 10M vec3 * 16 bytes WGSL std430 stride = 160,000,000 bytes
        self.assertEqual(r1["limits_plan"]["total_storage_bytes"], 160_000_000)

    def test_sabotage_js_scalar_reassignment_in_if_and_loop(self):
        bad = {
            "source_code": """
import * as THREE from 'three/webgpu';
import { Fn, If, Loop, instancedArray, instanceIndex, float } from 'three/tsl';
const renderer = new THREE.WebGPURenderer();
await renderer.init();
renderer.backend.device.lost.then(() => {});
const buf = instancedArray(64, 'float');
const badCompute = Fn(() => {
  let acc = buf.element(instanceIndex).toFloat();
  If(acc.greaterThan(0.5), () => {
    acc = acc.add(1.0);
  });
  buf.element(instanceIndex).assign(acc);
})().compute(64);
renderer.compute(badCompute);
""",
            "materials": [],
            "uniforms": [],
        }
        codes = self._error_codes(bad)
        self.assertIn("js_var_reassignment_in_tsl_branch", codes)

    def test_sabotage_wrong_imports_missing_init_deprecated_symbols(self):
        bad = {
            "source_code": """
import * as THREE from 'three';
import { Fn, PI2, transformedNormalView, transformedNormalWorld, pass } from 'three/tsl';
import { dof } from 'three/addons/tsl/display/DepthOfFieldNode.js';
const renderer = new THREE.WebGPURenderer();
await renderer.computeAsync(myCompute);
const pp = new THREE.PostProcessing(renderer);
const f = Fn((a, b) => a.add(b).mul(PI2));
pp.outputNode = dof(c, d, { focus: 4.0, aperture: 0.02 });
""",
            "materials": [],
            "uniforms": [],
        }
        codes = self._error_codes(bad)
        self.assertIn("wrong_three_import", codes)
        self.assertIn("missing_renderer_init", codes)
        self.assertIn("deprecated_compute_async", codes)
        self.assertIn("deprecated_postprocessing", codes)
        self.assertIn("deprecated_pi2", codes)
        self.assertIn("deprecated_transformed_normal_view", codes)
        self.assertIn("deprecated_transformed_normal_world", codes)
        self.assertIn("legacy_dof_options_object", codes)
        self.assertIn("fn_missing_param_destructure", codes)

    def test_sabotage_blocking_device_lost_and_bypassed_pipeline(self):
        bad = {
            "source_code": """
import * as THREE from 'three/webgpu';
import { pass } from 'three/tsl';
const renderer = new THREE.WebGPURenderer();
await renderer.init();
await renderer.backend.device.lost;
const pipeline = new THREE.RenderPipeline(renderer);
pipeline.outputNode = pass(scene, camera).getTextureNode('output');
renderer.render(scene, camera);
""",
            "materials": [],
            "uniforms": [],
        }
        codes = self._error_codes(bad)
        self.assertIn("blocking_await_device_lost", codes)
        self.assertIn("render_pipeline_not_invoked", codes)
        self.assertIn("bypassed_render_pipeline", codes)

    def test_sabotage_opacity_without_transparent_and_physical_on_standard(self):
        bad = copy.deepcopy(self.base)
        bad["source_code"] = """
import * as THREE from 'three/webgpu';
import { float } from 'three/tsl';
const mat = new THREE.MeshStandardNodeMaterial();
mat.clearcoatNode = float(1.0);
mat.opacityNode = float(0.5);
"""
        bad["materials"] = [
            {"name": "bad_mat", "material_class": "MeshStandardNodeMaterial", "roughness": 1.4, "metalness": -0.2, "clearcoat": 1.0, "opacity": 0.5, "transparent": False},
            {"name": "bad_glass", "material_class": "MeshPhysicalNodeMaterial", "roughness": 0.1, "metalness": 0.85, "transmission": 0.9, "ior": 4.2},
        ]
        bad["uniforms"] = [
            {"name": "uBadRange", "type": "float", "min": 0.0, "max": 1.0, "default": 2.5},
            {"name": "1invalid", "type": "vec9", "default": 0},
        ]
        codes = self._error_codes(bad)
        self.assertIn("physical_node_on_standard_material", codes)
        self.assertIn("opacity_without_transparent_flag", codes)
        self.assertIn("roughness_out_of_range", codes)
        self.assertIn("metalness_out_of_range", codes)
        self.assertIn("physical_props_require_physical_material", codes)
        self.assertIn("opacity_missing_transparent", codes)
        self.assertIn("metallic_transmission_conflict", codes)
        self.assertIn("ior_out_of_range", codes)
        self.assertIn("uniform_range_invalid", codes)
        self.assertIn("invalid_uniform_name", codes)
        self.assertIn("invalid_uniform_type", codes)

    def test_sabotage_storage_limit_and_workgroup_overflow(self):
        bad = copy.deepcopy(self.compute_bundle)
        bad["required_limits"] = {}
        bad["compute"]["workgroup_size"] = [256]
        codes = self._error_codes(bad)
        self.assertIn("storage_binding_exceeds_limit", codes)
        self.assertIn("workgroup_x_exceeds_limit", codes)
        self.assertIn("workgroup_invocations_exceed_limit", codes)

    def test_cli_exit_codes_0_2_1(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            r_ok = subprocess.run([sys.executable, str(CLI), str(COUPON), "--out-dir", str(out)], capture_output=True, text=True)
            self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)
            self.assertTrue((out / "normalized_tsl_header.js").is_file())

            bad_js = Path(td) / "bad.js"
            bad_js.write_text("import * as THREE from 'three';\nconst r = new THREE.WebGPURenderer();\n", encoding="utf-8")
            r_fail = subprocess.run([sys.executable, str(CLI), str(bad_js)], capture_output=True, text=True)
            self.assertEqual(r_fail.returncode, 2)

            r_bad_in = subprocess.run([sys.executable, str(CLI), str(Path(td) / "nope.json")], capture_output=True, text=True)
            self.assertEqual(r_bad_in.returncode, 1)


if __name__ == "__main__":
    unittest.main()
