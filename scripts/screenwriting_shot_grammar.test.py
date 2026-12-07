"""Unit & sabotage tests for scripts/screenwriting_shot_grammar.py and blender.preprod.screenwriting_shot_grammar."""
from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import jsonschema
import yaml

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "screenwriting_shot_grammar.py"
IMPL = ROOT / "recipes" / "blender" / "blender.preprod.screenwriting_shot_grammar" / "impl" / "screenwriting_shot_grammar.py"
SCHEMA = ROOT / "references" / "shot-plan.schema.json"
SPOT_15S = ROOT / "recipes" / "blender" / "blender.preprod.screenwriting_shot_grammar" / "fixtures" / "coupon" / "story_plan.json"
SPOT_30S = ROOT / "recipes" / "blender" / "blender.preprod.screenwriting_shot_grammar" / "fixtures" / "heldout" / "t1" / "input" / "story_plan.json"
SHORT_3ACT = ROOT / "recipes" / "blender" / "blender.preprod.screenwriting_shot_grammar" / "fixtures" / "heldout" / "t2" / "input" / "story_plan.json"


def _load_impl():
    spec = importlib.util.spec_from_file_location("ssg_impl_test", IMPL)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class ScreenwritingShotGrammarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ssg = _load_impl()
        cls.plan15 = json.loads(SPOT_15S.read_text(encoding="utf-8"))
        cls.plan30 = json.loads(SPOT_30S.read_text(encoding="utf-8"))
        cls.plan3act = json.loads(SHORT_3ACT.read_text(encoding="utf-8"))
        cls.schema = json.loads(SCHEMA.read_text(encoding="utf-8"))

    def _error_codes(self, plan: dict) -> set[str]:
        res = self.ssg.validate_story_plan(plan)
        return {f["code"] for f in res["report"]["findings"] if f["severity"] == "error"}

    def test_valid_15s_30s_and_3act_plans_pass_and_match_json_schema(self):
        validator = jsonschema.Draft202012Validator(self.schema)
        for plan in (self.plan15, self.plan30, self.plan3act):
            res = self.ssg.validate_story_plan(plan)
            self.assertTrue(res["report"]["ok"], res["report"]["findings"])
            validator.validate(res["shot_plan"])
            self.assertEqual(len(res["bridge"]["render_tasks"]), len(res["shot_plan"]["shots"]))
            self.assertIn("# SHOTS", res["shots_md"])

    def test_sabotage_premise_bookends_and_subplot(self):
        bad = copy.deepcopy(self.plan15)
        bad["premise"]["controlling_cause"] = ""
        bad["premise"]["final_image"] = bad["premise"]["opening_image"]
        bad["premise"]["premise_count"] = 2
        bad["subplots"] = [{"name": "random_b_story", "relation_to_main": "unrelated"}]
        codes = self._error_codes(bad)
        self.assertIn("incomplete_controlling_idea", codes)
        self.assertIn("static_bookend_images", codes)
        self.assertIn("multiple_premises", codes)
        self.assertIn("disconnected_subplot", codes)

    def test_sabotage_flat_exposition_scene_and_scene_token(self):
        bad = copy.deepcopy(self.plan15)
        bad["scenes"][1]["id"] = "Lookdev Proof"
        bad["scenes"][1]["value_open"] = "+"
        bad["scenes"][1]["value_close"] = "+"
        bad["scenes"][1]["turning_point_mechanism"] = "exposition"
        codes = self._error_codes(bad)
        self.assertIn("invalid_scene_token", codes)
        self.assertIn("flat_scene_no_value_turn", codes)
        self.assertIn("invalid_turning_mechanism", codes)

    def test_sabotage_commercial_hook_cta_and_unfilmable_action(self):
        bad = copy.deepcopy(self.plan30)
        bad["beats"]["hook_s"] = 3.2
        bad["scenes"][0]["shots"][0]["action"] = "We see the hero thinks about his past"
        bad["scenes"][2]["shots"][-1]["duration_s"] = 0.8
        bad["scenes"][2]["duration_s"] = 6.3
        codes = self._error_codes(bad)
        self.assertIn("late_commercial_hook", codes)
        self.assertIn("unfilmable_action_prose", codes)
        self.assertIn("rushed_final_cta_hold", codes)

    def test_sabotage_three_act_beats_and_coincidence_and_act_climax_charge(self):
        bad = copy.deepcopy(self.plan3act)
        bad["beats"]["catalyst_s"] = 30.0  # 25% > 20%
        bad["beats"]["protagonist_chose_act2"] = False
        bad["beats"]["midpoint_s"] = 30.0  # 25% off center
        bad["beats"]["all_is_lost_polarity"] = "false_victory"  # same as midpoint
        bad["beats"]["coincidence_after_midpoint"] = True
        bad["scenes"][2]["value_close"] = "+"  # same charge as Act 3 climax
        bad["scenes"][2]["value_open"] = "-"
        codes = self._error_codes(bad)
        self.assertIn("late_catalyst", codes)
        self.assertIn("passive_act2_entry", codes)
        self.assertIn("midpoint_off_center", codes)
        self.assertIn("midpoint_ail_same_polarity", codes)
        self.assertIn("deus_ex_machina_after_midpoint", codes)
        self.assertIn("same_charge_last_two_acts", codes)

    def test_sabotage_shot_timing_and_missing_transition_third_element(self):
        bad = copy.deepcopy(self.plan15)
        bad["scenes"][1]["shots"][0]["duration_s"] = 6.0  # mismatches scene duration & >4.5s static
        bad["scenes"][1]["shots"][0]["framing"] = "ULTRA_WEIRD"
        bad["scenes"][1]["transition_in"] = {"third_element": ""}
        codes = self._error_codes(bad)
        self.assertIn("scene_shot_duration_mismatch", codes)
        self.assertIn("commercial_shot_too_static", codes)
        self.assertIn("invalid_framing", codes)
        self.assertIn("missing_transition_third_element", codes)

    def test_cli_yaml_support_schema_validation_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as td:
            yml_path = Path(td) / "spot.yaml"
            yml_path.write_text(yaml.safe_dump(self.plan15, sort_keys=False), encoding="utf-8")
            out = Path(td) / "out"
            r_ok = subprocess.run(
                [sys.executable, str(CLI), str(yml_path), "--validate-schema", "--out-dir", str(out)],
                capture_output=True, text=True,
            )
            self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)
            self.assertTrue((out / "shot_plan.json").is_file())
            self.assertTrue((out / "director_recipe_bridge.json").is_file())
            self.assertTrue((out / "shots_table.md").is_file())

            bad = copy.deepcopy(self.plan15)
            bad["scenes"][1]["value_close"] = bad["scenes"][1]["value_open"]
            bad_p = Path(td) / "bad.json"
            bad_p.write_text(json.dumps(bad), encoding="utf-8")
            r_fail = subprocess.run([sys.executable, str(CLI), str(bad_p)], capture_output=True, text=True)
            self.assertEqual(r_fail.returncode, 2)

            r_bad_in = subprocess.run([sys.executable, str(CLI), str(Path(td) / "missing.yaml")], capture_output=True, text=True)
            self.assertEqual(r_bad_in.returncode, 1)


if __name__ == "__main__":
    unittest.main()
