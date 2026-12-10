#!/usr/bin/env python3
"""Prepare anonymous swapped A/B trials; --execute runs fresh blind judge sessions.

Default is preparation only (no paid requests). Supports two execution runners:
  - hermes       : fresh `hermes chat --oneshot` sessions (default)
  - advisor-lane : fresh Claude sessions via `advisor-lane` (parses JSON verdicts,
                   checks swapped order consistency + optional --null-pair tie/tie,
                   and writes a machine-generated numeric critic-receipt.json).

Raw logs/process receipts from `hermes` are not verified image-view evidence or
automatic promotion. Audit native sessions before using either verdict. No
arbitrary shell commands are interpolated.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
from PIL import Image

DEFAULT_ADVISOR_LANE = "/Users/kvn/workspace/repos/home/tools/advisor-lane"


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _extract_json_obj(raw: str):
    """Extract a JSON verdict dict from advisor-lane/Claude stdout or raw JSON text."""
    raw = raw.strip()
    if not raw:
        return None
    outer = None
    try:
        outer = json.loads(raw)
    except ValueError:
        for line in reversed(raw.splitlines()):
            line = line.strip()
            if not line:
                continue
            try:
                outer = json.loads(line)
                break
            except ValueError:
                continue
    if isinstance(outer, dict) and "preference" in outer:
        return outer
    text = outer.get("result") if isinstance(outer, dict) and isinstance(outer.get("result"), str) else raw
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    blob = m.group(1) if m else text
    start = blob.find("{")
    end = blob.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(blob[start:end + 1])
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            return None
    return None


def _to_float(val):
    try:
        return float(val) if val is not None else None
    except (TypeError, ValueError):
        return None


def run(target,parent,candidate,brief,output,provider,model,preferences,hermes='hermes',hermes_arg=None,
        execute=False,timeout=300,max_turns=12,runner='hermes',advisor_lane=DEFAULT_ADVISOR_LANE,
        null_pair=False,critic_receipt=None):
    if timeout<=0 or max_turns<=0:raise ValueError('positive timeout/turn budget required')
    if runner not in {'hermes','advisor-lane'}:raise ValueError('unsupported runner: '+str(runner))
    sources={k:Path(v).resolve() for k,v in [('target',target),('parent',parent),('candidate',candidate),('brief',brief),('preferences',preferences)]}
    for path in sources.values():
        if not path.is_file():raise ValueError('missing input: '+str(path))
    images={}
    for name in ['target','parent','candidate']:
        with Image.open(sources[name]) as im:images[name]=im.convert('RGB')
    if len({im.size for im in images.values()})!=1:raise ValueError('evidence dimensions differ')
    text=sources['brief'].read_text()
    template=(Path(__file__).resolve().parents[1]/'templates/judge-ab.md').read_text()
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=False)
    mapping={'trial-1':{'A':'parent','B':'candidate'},'trial-2':{'A':'candidate','B':'parent'}}
    if null_pair:
        mapping['null-1']={'A':'parent','B':'parent'}
        mapping['null-2']={'A':'parent','B':'parent'}
    manifest=dict(inputs={k:{'path':str(p),'sha256':sha(p)} for k,p in sources.items()},
                  mapping=mapping,runner=runner,requested_provider=provider,requested_model=model,
                  review_verified=False,promotion='not-authorized',trials=[],verdicts=[],
                  swapped_orders=0,null_pair_result=None,scores={})
    failed=False
    swapped_winners=[]
    null_prefs=[]
    parent_scores=[]
    cand_scores=[]
    for trial,decode in mapping.items():
        folder=output/trial;folder.mkdir()
        for label,name in [('TARGET','target'),*decode.items()]:images[name].save(folder/(label+'.png'))
        prompt=template.replace('{{BRIEF}}',text).replace('{{OWNER_PREFERENCES}}',sources['preferences'].read_text())
        for key in ['TARGET','A','B']:prompt=prompt.replace('{{'+key+'}}',str(folder/(key+'.png')))
        if runner=='advisor-lane':
            prompt+='\nAlso include numeric 1.0-10.0 scores calibrated against TARGET (9.0): "score_A": number, "score_B": number, "target_anchor": 9.0.\n'
        prompt+='\nRead no files outside these three images and this prompt. Return JSON only; do not write files.\n'
        path=folder/'prompt.md';path.write_text(prompt)
        if runner=='advisor-lane':
            argv=[advisor_lane,'--model',model,'--allowedTools','Read','--timeout',str(timeout)]
        else:
            argv=[hermes,*(hermes_arg or []),'chat','--oneshot','-Q','--provider',provider,'-m',model,
                  '-t','file,vision','--safe-mode','--in',str(folder),'--format','stream-json',
                  '--max-turns',str(max_turns),'--query-file',str(path)]
        receipt=dict(argv=argv,runner=runner,prompt_sha256=sha(path),
                     image_hashes={k:sha(folder/(k+'.png')) for k in ['TARGET','A','B']},
                     status='prepared',exit_code=None,started_at=None,elapsed_seconds=None)
        if execute:
            receipt['started_at']=datetime.now(timezone.utc).isoformat();start=time.monotonic()
            env=dict(os.environ)
            if runner=='advisor-lane' and not env.get('ADVISOR_SLOT_ROOT'):
                env['ADVISOR_SLOT_ROOT']=str(Path.home()/'workspace/sandbox/shared/advisor-slots')
            try:
                with (folder/'stream.jsonl').open('x') as log,(folder/'stderr.log').open('x') as err:
                    if runner=='advisor-lane':
                        with path.open('r',encoding='utf-8') as pin:
                            result=subprocess.run(argv,cwd=folder,stdin=pin,stdout=log,stderr=err,env=env,timeout=timeout+30,check=False)
                    else:
                        result=subprocess.run(argv,cwd=folder,stdin=subprocess.DEVNULL,stdout=log,stderr=err,env=env,timeout=timeout+10,check=False)
                receipt.update(exit_code=result.returncode,status='executed-needs-evidence-audit' if result.returncode==0 else 'failed')
            except subprocess.TimeoutExpired:
                receipt.update(status='timeout',exit_code=124)
            except OSError as e:
                receipt.update(status='launch-failed',exit_code=127,error=str(e))
            receipt['elapsed_seconds']=time.monotonic()-start
            failed |= receipt['exit_code']!=0
            if receipt['exit_code']==0 and runner=='advisor-lane':
                parsed=_extract_json_obj((folder/'stream.jsonl').read_text(encoding='utf-8',errors='replace'))
                if parsed is None:
                    receipt['status']='parse-failed'
                    failed=True
                else:
                    pref=str(parsed.get('preference','unknown')).strip()
                    winner=decode.get(pref,'tie' if pref.lower()=='tie' else 'unknown')
                    sA=_to_float(parsed.get('score_A'))
                    sB=_to_float(parsed.get('score_B'))
                    verdict_row={
                        'trial':trial,'order':f"{decode['A']}/{decode['B']}",
                        'preference':pref,'winner':winner,
                        'score_A':sA,'score_B':sB,
                        'brief_status':parsed.get('brief_status','unknown'),
                        'regressions':parsed.get('regressions') or [],
                        'reasons':parsed.get('reasons') or [],
                    }
                    if trial.startswith('null-'):
                        null_prefs.append(pref.lower())
                    else:
                        s_par=sA if decode['A']=='parent' else sB
                        s_cand=sA if decode['A']=='candidate' else sB
                        verdict_row['score_parent']=s_par
                        verdict_row['score_candidate']=s_cand
                        if s_par is not None:parent_scores.append(s_par)
                        if s_cand is not None:cand_scores.append(s_cand)
                        swapped_winners.append(winner)
                    receipt['verdict']=verdict_row
                    receipt['status']='parsed'
                    manifest['verdicts'].append(verdict_row)
        (folder/'receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
        manifest['trials'].append({'trial':trial,'receipt':str((folder/'receipt.json').relative_to(output)),'status':receipt['status']})
        # Incremental records survive a disconnected worker. This manifest is a
        # new run's progress file, never an accepted evidence image/selector.
        (output/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
        if failed:break  # Do not spend another request after a failed transport.
    manifest['inputs_unchanged']=all(sha(p)==manifest['inputs'][k]['sha256'] for k,p in sources.items())
    if not manifest['inputs_unchanged']:failed=True
    if runner=='advisor-lane' and execute and not failed:
        manifest['swapped_orders']=len(swapped_winners)
        if null_pair:
            manifest['null_pair_result']='tie/tie' if (len(null_prefs)>=2 and all(p=='tie' for p in null_prefs)) else 'fail'
        consistent=len(swapped_winners)>=2 and len(set(swapped_winners))==1 and swapped_winners[0] in {'candidate','parent','tie'}
        manifest['consistent']=consistent
        manifest['winner']=swapped_winners[0] if consistent else 'inconclusive'
        manifest['scores']={
            'target_anchor':9.0,
            'parent_mean':round(sum(parent_scores)/len(parent_scores),2) if parent_scores else None,
            'candidate_mean':round(sum(cand_scores)/len(cand_scores),2) if cand_scores else None,
        }
        manifest['review_verified']=bool(manifest['inputs_unchanged'] and len(swapped_winners)>=2 and (not null_pair or manifest['null_pair_result']=='tie/tie'))
        rc_path=Path(critic_receipt).resolve() if critic_receipt else (output/'critic-receipt.json')
        rc_path.parent.mkdir(parents=True,exist_ok=True)
        critic_payload={
            'schema':'dream-loop.critic-receipt/1',
            'tool':'ab_judge.py',
            'runner':runner,
            'model':model,
            'status':'PASS' if (consistent and (not null_pair or manifest['null_pair_result']=='tie/tie')) else 'INCONCLUSIVE',
            'winner':manifest['winner'],
            'consistent':consistent,
            'swapped_orders':manifest['swapped_orders'],
            'null_pair_result':manifest['null_pair_result'],
            'scores':manifest['scores'],
            'candidate_score':manifest['scores']['candidate_mean'],
            'parent_score':manifest['scores']['parent_mean'],
            'verdicts':manifest['verdicts'],
            'inputs':manifest['inputs'],
            'generated_at':datetime.now(timezone.utc).isoformat(),
        }
        rc_path.write_text(json.dumps(critic_payload,indent=2)+'\n')
        manifest['critic_receipt']=str(rc_path)
    (output/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    return manifest,failed


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['target','parent','candidate','brief','output']:p.add_argument(key)
    p.add_argument('--provider',default='anthropic');p.add_argument('--model',required=True)
    p.add_argument('--preferences',required=True,help='resolved scoped OWNER-PREFERENCES excerpt')
    p.add_argument('--runner',choices=['hermes','advisor-lane'],default='hermes')
    p.add_argument('--advisor-lane',default=DEFAULT_ADVISOR_LANE)
    p.add_argument('--null-pair',action='store_true',help='also run 2 byte-identical parent-vs-parent null trials')
    p.add_argument('--critic-receipt',default=None,help='optional path to persist machine-generated critic-receipt.json')
    p.add_argument('--hermes',default='hermes');p.add_argument('--hermes-arg',action='append')
    p.add_argument('--execute',action='store_true');p.add_argument('--timeout',type=int,default=300)
    p.add_argument('--max-turns',type=int,default=12)
    a=p.parse_args()
    try:m,failed=run(**vars(a))
    except (ValueError,OSError) as e:p.exit(2,str(e)+'\n')
    print(json.dumps({'trials':m['trials'],'review_verified':m['review_verified'],'scores':m.get('scores'),'winner':m.get('winner'),'null_pair_result':m.get('null_pair_result'),'critic_receipt':m.get('critic_receipt')}))
    if failed:p.exit(2,'Execution incomplete; inspect receipts, do not promote.\n')


if __name__=='__main__':main()
