import json
from pathlib import Path

c = json.loads((Path(__file__).resolve().parents[1] / 'skill.contract.json').read_text())
assert c['schema'] == 'vesl.skill.v1'
assert c['id'] == 'blender.etude.electric_dreams_full_demo'
assert c['level'] == 3
assert c['domain'] == 'blender'
assert len(c['requires']) == 4
