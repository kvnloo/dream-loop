import json
from pathlib import Path

c = json.loads((Path(__file__).parents[1] / 'skill.contract.json').read_text())
assert c['id'] == 'sim.pcg.spatial_exclusion' and c['level'] == 1 and c['domain'] == 'sim'
assert c['entry']['runtime'] == 'python3.12' and c['verifier']['deterministic'] is True
