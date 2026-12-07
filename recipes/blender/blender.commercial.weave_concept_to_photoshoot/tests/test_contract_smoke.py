"""Contract smoke tests for blender.commercial.weave_concept_to_photoshoot."""
import json
from pathlib import Path

MOD = Path(__file__).resolve().parent.parent


def test_contract_and_skill_present():
    contract = json.loads((MOD / "skill.contract.json").read_text())
    assert contract["id"] == "blender.commercial.weave_concept_to_photoshoot"
    assert contract["entry"]["runtime"] == "blender-bpy"
    assert contract["effects"]["network"] is False
    assert (MOD / "SKILL.md").is_file()
    assert (MOD / contract["entry"]["file"]).is_file()
    assert (MOD / contract["verifier"]["file"]).is_file()


if __name__ == "__main__":
    test_contract_and_skill_present()
    print("OK: contract smoke test passed")
