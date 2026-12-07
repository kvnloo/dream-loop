import json
from pathlib import Path

c = json.loads((Path(__file__).parents[1] / 'skill.contract.json').read_text())
assert c['id'] == 'godot.vehicle.jolt_offroad'
assert c['level'] == 1
assert c['domain'] == 'godot'
assert c['entry']['runtime'] == 'godot-4.7'
assert c['env_pin']['physics'] == 'jolt'
