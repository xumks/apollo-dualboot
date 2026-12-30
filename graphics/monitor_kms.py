"""Future fixed-endpoint KMS result reader; never boots or changes phone state."""
import copy
import json
import sys
import monitor_results

MODE='test-only'
original_assess=monitor_results.assess

def scan_valid(body):
    scan, rows = body.get('scan'), body.get('planes')
    if not isinstance(scan,list) or len(scan)!=4 or not all(type(v) is int and v>=0 for v in scan):
        return False
    if not isinstance(rows,list) or not rows or len(rows)!=min(scan[1],8):
        return False
    seen=set()
    passing=[]
    for row in rows:
        if not isinstance(row,list) or len(row)!=15 or not all(type(v) is int for v in row):
            return False
        plane,kind,fmt,*rest=row
        if plane<=0 or plane in (58,scan[0]) or plane in seen or kind not in (0,1) or fmt not in (-1,1):
            return False
        seen.add(plane)
        steps=rest[:7]
        records,matches,limited,err,conflict=rest[7:]
        if not 0<=matches<=records<=4 or limited not in (0,1) or err<0 or conflict not in (0,1):
            return False
        if steps==[-1]*7:
            continue
        if steps[6]!=0:
            return False
        if not conflict and all(steps[i]==0 for i in (0,1,4,6)):
            passing.append(plane)
    return bool(passing) and body.get('plane_id')==passing[0] and body.get('restored') is False

def valid_g3(body):
    return (body.get('g3') is True and body.get('profile')=='short-display' and
            body.get('gpu650') is True and body.get('vendor')==0x5143 and
            body.get('rendered')==body.get('presented')==240 and
            body.get('flip_error')==body.get('vk_error')==0 and
            11950<=body.get('elapsed_ms',0)<=16000 and 0<body.get('max_gap_ms',0)<=500)

def assess(status,graphics,limit):
    if limit!=3 or graphics.get('planned_stages')!=3: raise ValueError('KMS stage gate differs')
    query=copy.deepcopy(graphics);query['planned_stages']=2
    query['results'][2]=dict(name='vulkan-offscreen',done=False,stdout='',timed_out=False)
    result=original_assess(status,query,2)
    worker=graphics['results'][2]
    if worker.get('name')!='kms-colour-bars': raise ValueError('Not a KMS worker')
    try: body=json.loads(worker.get('stdout',''))
    except (ValueError,TypeError): body={}
    passed=worker.get('done') and worker.get('exit_code')==0 and not worker.get('timed_out') and not worker.get('truncated')
    passed=passed and body.get('passed') is True and body.get('test_only_passed') is True
    if body.get('profile')=='short-display':
        passed=passed and MODE in ('display','g3','g4') and body.get('active_seen') is True
        passed=passed and (body.get('crtc_id'),body.get('plane_id'))==(184,80)
        passed=passed and body.get('events')==[0,0,0,0,0,-1,-1]
    if MODE in ('g3','g4') or 'g3' in body:
        passed=passed and MODE in ('g3','g4') and valid_g3(body)
        result['shader_pipeline_tested']=bool(passed)
    if MODE=='g4' or 'g4' in body:
        passed=passed and MODE=='g4' and body.get('g4') is True and body.get('commits')==2
        result['checks']['wayland_gpu']=bool(passed)
        result['checks']['ncm_keyboard']=body.get('keys',0)>0
        result['checks']['ncm_pointer']=body.get('motions',0)>body.get('clicks',0)>0
    if 'holds_5s' in body or 'flips' in body:
        passed=passed and body.get('holds_5s')==3 and body.get('flips')==[0]*4
    if 'scan' in body or 'planes' in body:
        passed=passed and MODE=='test-only' and scan_valid(body)
    passed=passed and ((MODE in ('display','g3','g4') and body.get('display_changed') is True and body.get('restored') is True) or
                      (MODE=='test-only' and body.get('display_changed') is False))
    result['checks']['kms-colour-bars']=bool(passed);result['passed']=all(result['checks'].values())
    result['display_modeset_tested']=MODE in ('display','g3','g4') and bool(passed)
    return result

if __name__=='__main__':
    if '--kms-mode' in sys.argv:
        index=sys.argv.index('--kms-mode');MODE=sys.argv[index+1];del sys.argv[index:index+2]
    if MODE not in ('test-only','display','g3','g4'): raise SystemExit('Fixed KMS mode required')
    if '--expected-stages' not in sys.argv: sys.argv+=['--expected-stages','3']
    monitor_results.assess=assess;monitor_results.main()
