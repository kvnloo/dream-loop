import json
from pathlib import Path
c = json.loads((Path(__file__).parents[1] / 'skill.contract.json').read_text())
assert c['id'] == 'blender.lightfx.canopy_volumetric_caustics' and c['level'] == 1
