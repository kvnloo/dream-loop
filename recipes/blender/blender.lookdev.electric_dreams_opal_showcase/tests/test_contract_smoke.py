import json
from pathlib import Path
c = json.loads((Path(__file__).parents[1] / 'skill.contract.json').read_text())
assert c['id'] == 'blender.lookdev.electric_dreams_opal_showcase' and c['level'] == 2
