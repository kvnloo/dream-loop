"""Contract smoke tests for blender.preprod.screenwriting_shot_grammar."""
import json
from pathlib import Path

MOD = Path(__file__).resolve().parent.parent


def test_contract_and_skill_present():
    contract = json.loads((MOD / "skill.contract.json").read_text(encoding="utf-8"))
    assert contract["id"] == "blender.preprod.screenwriting_shot_grammar"
    assert contract["domain"] == "blender"
    assert contract["entry"]["runtime"] == "python3.12"
    assert contract["effects"]["network"] is False
    assert (MOD / "SKILL.md").is_file()
    assert (MOD / contract["entry"]["file"]).is_file()
    assert (MOD / contract["verifier"]["file"]).is_file()


if __name__ == "__main__":
    test_contract_and_skill_present()
    print("OK: screenwriting_shot_grammar contract smoke test passed")
