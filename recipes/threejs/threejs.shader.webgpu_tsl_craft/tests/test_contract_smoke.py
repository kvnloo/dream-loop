"""Contract smoke tests for threejs.shader.webgpu_tsl_craft."""
import json
from pathlib import Path

MOD = Path(__file__).resolve().parent.parent


def test_contract_and_skill_present():
    contract = json.loads((MOD / "skill.contract.json").read_text(encoding="utf-8"))
    assert contract["id"] == "threejs.shader.webgpu_tsl_craft"
    assert contract["domain"] == "threejs"
    assert contract["entry"]["runtime"] == "python3.12"
    assert contract["effects"]["network"] is False
    assert (MOD / "SKILL.md").is_file()
    assert (MOD / contract["entry"]["file"]).is_file()
    assert (MOD / contract["verifier"]["file"]).is_file()


if __name__ == "__main__":
    test_contract_and_skill_present()
    print("OK: webgpu_tsl_craft contract smoke test passed")
