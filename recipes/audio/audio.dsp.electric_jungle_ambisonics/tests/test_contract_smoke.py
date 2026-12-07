import json
from pathlib import Path

mod_dir = Path(__file__).parents[1]
contract = json.loads((mod_dir / 'skill.contract.json').read_text())
assert contract['schema'] == 'vesl.skill.v1'
assert contract['id'] == 'audio.dsp.electric_jungle_ambisonics'
assert contract['level'] == 1
assert contract['domain'] == 'audio'
assert contract['entry']['runtime'] == 'python3.12'
assert contract['entry']['file'] == 'impl/motor_ambisonics.py'
assert contract['env_pin']['sample_rate'] == 48000
assert contract['effects']['network'] is False
assert contract['verifier']['deterministic'] is True
assert (mod_dir / contract['entry']['file']).is_file()
assert (mod_dir / contract['verifier']['file']).is_file()
