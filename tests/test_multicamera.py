"""Synthetic fixtures only. Never register these objects or metrics in the running application."""
import copy

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from obra.analysis import prepare_sample
from obra.api import create_app
from obra.appearance import describe,similarity
from obra.inventory import scan
from obra.multicamera import configuration,generate,review_proposal,save_configuration,save_truth,state
from obra.storage import read_json,settings,source_identity,source_key,write_json


@pytest.fixture
def setup(tmp_path):
    root=tmp_path/'photos';root.mkdir()
    for i,color in enumerate(('red','green','blue')):
        Image.new('RGB',(32,24),color).save(root/f'20260101-1200{i*15:02d}.jpg')
    path=tmp_path/'config.json';write_json(path,{'images_root':str(root),'output_dir':'results'})
    c=settings(path,True);inv=scan(c);sample=prepare_sample(c,3)
    rp=c['out']/'reviews'/f"{sample['id']}.json";r=read_json(rp);r['target_class']='car';write_json(rp,r)
    pattern=Image.new('RGB',(32,32),'white')
    for x in range(32):
        for y in range(32):pattern.putpixel((x,y),(20,40,80) if (x//4+y//4)%2 else (210,180,120))
    feature=describe(pattern,[0,0,1,1])
    box={'id':'0','class':'car','score':.9,'box':[.1,.1,.8,.8],'appearance_v2':feature}
    run={'signature':'unit-run','sample_id':sample['id'],'parameters':{'class':'car'},'images':{e['id']:{'source_sha256':e['sha256'],'boxes':[copy.deepcopy(box)]} for e in inv['entries']}}
    write_json(c['out']/'run.json',run)
    config={'schema_version':1,'source_root':source_identity(c),'works':[{'id':'test-work','name':'Unit fixture work','verified':True,'evidence':'Unit fixture only'}],
            'cameras':[{'id':name,'name':name,'work_id':'test-work','verified':True,'evidence':'Unit fixture only','clock_verified':True,'clock_evidence':'Unit fixture only','zones':[{'id':'zone','name':'Unit fixture zone','rect':[0,0,1,1]}]} for name in ('A','B','C')],
            'assignments':[{'image_id':e['id'],'source_key':source_key(e),'camera_id':cam,'verified':True,'evidence':'Unit fixture only'} for e,cam in zip(inv['entries'],('A','B','C'))],
            'relations':[{'id':a+b,'from_camera':a,'to_camera':b,'from_zone':'zone','to_zone':'zone','kind':'transit','min_seconds':0,'max_seconds':60,'verified':True,'evidence':'Unit fixture transition only'} for a,b in (('A','B'),('B','C'),('A','C'))]}
    save_configuration(c,config,configuration(c)[1])
    return path,c,inv,config,run


def change_config(setup,edit):
    _,c,_,_,_=setup
    value,revision=configuration(c);edit(value);save_configuration(c,value,revision)


def vote(c,proposal,status):
    return review_proposal(c,proposal['id'],{'status':status,'reviewer':'Unit fixture reviewer','notes':'Unit fixture evidence only','context':state(c)['context']})


def test_uniform_color_is_not_spatial_identity_evidence():
    feature=describe(Image.new('RGB',(32,32),'red'),[0,0,1,1])
    assert feature['contrast']<.025 and similarity(feature,feature) is None


def test_same_color_histogram_with_different_pattern_does_not_create_identity(setup):
    _,c,_,_,run=setup
    values=list(run['images'].values())
    for v in values[1:]:
        feature=v['boxes'][0]['appearance_v2']
        feature['pattern']=[-x for x in feature['pattern']]
    # Restrict to A -> B: same class/time/histogram, opposite spatial evidence.
    change_config(setup,lambda value:value['relations'].__setitem__(slice(None),value['relations'][:1]))
    write_json(c['out']/'run.json',run)
    assert generate(c)['proposals']==[]


def test_overlap_can_compare_clock_uncertainty_at_simultaneous_time(setup):
    _,c,*_=setup
    def edit(value):
        value['relations']=value['relations'][:1]
        value['relations'][0]['kind']='overlap'
        value['cameras'][1]['clock_offset_seconds']=-15
        value['cameras'][1]['time_uncertainty_seconds']=1
    change_config(setup,edit)
    assert len(generate(c)['proposals'])==1


@pytest.mark.parametrize('failure',['no_descriptor','different_class','unverified_clock','unverified_camera','unverified_work','wrong_zone','outside_time','stale_assignment'])
def test_class_and_near_time_are_never_sufficient(setup,failure):
    _,c,inv,config,run=setup
    if failure in ('no_descriptor','different_class'):
        for v in run['images'].values():
            if failure=='no_descriptor':v['boxes'][0].pop('appearance_v2')
        if failure=='different_class':
            for i,v in enumerate(run['images'].values()):v['boxes'][0]['class']=str(i)
        write_json(c['out']/'run.json',run)
    else:
        def edit(value):
            if failure=='unverified_clock':
                for camera in value['cameras']:camera['clock_verified']=False
            if failure=='unverified_camera':
                for camera in value['cameras']:camera['verified']=False
            if failure=='unverified_work':value['works'][0]['verified']=False
            if failure=='wrong_zone':
                for camera in value['cameras']:camera['zones'][0]['rect']=[0,0,.2,.2]
            if failure=='outside_time':
                for r in value['relations']:r['max_seconds']=1
            if failure=='stale_assignment':
                for a in value['assignments']:a['verified']=False
        change_config(setup,edit)
    assert generate(c)['proposals']==[]


def test_same_camera_never_yields_multicamera_link(setup):
    _,c,*_=setup
    def edit(value):
        for a in value['assignments']:a['camera_id']='A'
    change_config(setup,edit)
    assert generate(c)['proposals']==[]


def test_confirm_reject_uncertain_recompute_global_ids_and_history_through_api(setup):
    path,c,inv,config,run=setup
    change_config(setup,lambda value:value['relations'].__setitem__(slice(None),value['relations'][:1]))
    client=TestClient(create_app(path));s=client.post('/api/multicamera/generate').json()
    assert len(s['proposals'])==1
    p=s['proposals'][0]
    def decide(status):
        response=client.put('/api/multicamera/proposals/'+p['id'],json={'status':status,'reviewer':'Unit fixture reviewer','notes':'Unit fixture evidence only','context':s['context']})
        assert response.status_code==200
        return response.json()
    confirmed=decide('confirmed');nodes={n['id']:n for n in confirmed['nodes']}
    assert nodes[p['a']]['confirmed_global_id']==nodes[p['b']]['confirmed_global_id']
    history=next(o for o in confirmed['objects'] if len(o['observations'])==2)
    assert history['status']=='confirmed' and [n['camera_id'] for n in history['observations']]==['A','B']
    assert all(n['local_id'].endswith(':0') for n in history['observations'])
    rejected=decide('rejected');nodes={n['id']:n for n in rejected['nodes']}
    assert nodes[p['a']]['global_id']!=nodes[p['b']]['global_id']
    uncertain=decide('uncertain');nodes={n['id']:n for n in uncertain['nodes']}
    assert nodes[p['a']]['global_id']!=nodes[p['b']]['global_id']
    decisions=read_json(c['out']/'multicamera-decisions.json')
    assert len(decisions['history'])==3
    assert client.get('/api/images/'+inv['entries'][0]['id']+'/original').status_code==200


def test_rejected_pair_blocks_transitive_unions_and_conflicting_confirmation(setup):
    _,c,*_=setup
    s=generate(c);by_relation={p['evidence']['relation_id']:p for p in s['proposals']}
    assert len(by_relation)==3
    vote(c,by_relation['AC'],'rejected');vote(c,by_relation['AB'],'confirmed')
    with pytest.raises(ValueError,match='incompatible'):vote(c,by_relation['BC'],'confirmed')
    s=state(c);nodes={n['camera_id']:n for n in s['nodes']}
    assert nodes['A']['global_id']!=nodes['C']['global_id']
    assert any('transitividad' in conflict['reason'] for conflict in s['conflicts'])


def test_exact_copies_cannot_bypass_same_frame_constraint_by_transitivity(setup):
    _,c,inv,_,run=setup
    run['images'][inv['entries'][2]['id']]['source_sha256']=run['images'][inv['entries'][0]['id']]['source_sha256']
    write_json(c['out']/'run.json',run)
    s=generate(c);nodes={n['camera_id']:n for n in s['nodes']}
    assert nodes['A']['global_id']!=nodes['C']['global_id']
    assert any('copias exactas' in conflict['reason'] for conflict in s['conflicts'])


def test_ambiguous_candidates_and_two_detections_same_photo_do_not_merge(setup):
    _,c,_,_,run=setup
    change_config(setup,lambda value:value['relations'].__setitem__(slice(None),value['relations'][:1]))
    first=next(iter(run['images'].values()));other=copy.deepcopy(first['boxes'][0]);other.update(id='1',box=[.2,.2,.9,.9]);first['boxes'].append(other)
    write_json(c['out']/'run.json',run)
    s=generate(c);assert len(s['proposals'])==2
    assert all(not p['auto_group'] for p in s['proposals'])
    vote(c,s['proposals'][0],'confirmed')
    with pytest.raises(ValueError,match=r'misma (?:fotografía|captura)'):vote(c,s['proposals'][1],'confirmed')


def test_config_changes_invalidate_proposals_and_reject_stale_reviews(setup):
    _,c,*_=setup
    old=generate(c);p=old['proposals'][0]
    change_config(setup,lambda value:value['cameras'][0].update(clock_offset_seconds=1))
    s=state(c);assert s['generation_stale'] and s['proposals']==[]
    with pytest.raises(ValueError,match='Cambió'):review_proposal(c,p['id'],{'status':'confirmed','reviewer':'unit','notes':'unit','context':old['context']})


def test_metrics_require_independent_truth_and_count_fragmentation(setup):
    _,c,*_=setup
    change_config(setup,lambda value:value['relations'].__setitem__(slice(None),value['relations'][:1]))
    s=generate(c);assert s['evaluation']['precision'] is None and s['evaluation']['confirmed_fragments'] is None
    p=s['proposals'][0]
    payload={'label':'fixture-object','independently_verified':True,'reviewer':'Unit reviewer','notes':'Unit fixture only','context':s['context']}
    for n in (p['a'],p['b']):save_truth(c,n,payload)
    measured=state(c)['evaluation']
    assert measured['correct_links']==1 and measured['false_links']==0
    assert measured['precision']==1 and measured['confirmed_fragments']==1 and measured['provisional_fragments']==0
    vote(c,p,'confirmed');assert state(c)['evaluation']['confirmed_fragments']==0
    save_truth(c,p['b'],{**payload,'label':'different-fixture-object'})
    measured=state(c)['evaluation'];assert measured['false_links']==1 and measured['false_merged_groups']==1


def test_truth_not_derived_from_human_link_decisions(setup):
    _,c,*_=setup
    s=generate(c);vote(c,s['proposals'][0],'confirmed')
    assert state(c)['evaluation']['precision'] is None
    with pytest.raises(ValueError,match='independiente'):save_truth(c,s['nodes'][0]['id'],{'label':'x','independently_verified':False,'reviewer':'unit','notes':'unit','context':s['context']})


def test_manual_candidate_can_recover_missing_appearance_but_cannot_auto_merge(setup):
    path,c,_,_,run=setup
    for value in run['images'].values():value['boxes'][0].pop('appearance_v2')
    write_json(c['out']/'run.json',run);s=generate(c)
    assert s['proposals']==[]
    nodes={n['camera_id']:n for n in s['nodes']}
    client=TestClient(create_app(path))
    response=client.post('/api/multicamera/manual',json={'a':nodes['A']['id'],'b':nodes['B']['id'],'reviewer':'Unit fixture','notes':'Synthetic independent visual check only','context':s['context']})
    assert response.status_code==200
    manual=response.json()['proposals'][0]
    assert manual['origin']=='manual' and manual['status']=='uncertain'
    assert len(response.json()['objects'])==3
    confirmed=vote(c,manual,'confirmed')
    assert any(o['status']=='confirmed' and len(o['observations'])==2 for o in confirmed['objects'])


def test_empty_realistic_source_does_not_create_demo_detections(setup):
    _,c,*_=setup
    (c['out']/'run.json').unlink()
    s=generate(c)
    assert not s['nodes'] and not s['objects'] and not s['proposals']
    assert s['evaluation']['precision'] is None


def test_model_change_does_not_reuse_old_identity_decisions(setup):
    _,c,_,_,run=setup
    s=generate(c);vote(c,s['proposals'][0],'confirmed')
    run['signature']='different-unit-model';write_json(c['out']/'run.json',run)
    updated=state(c)
    assert updated['generation_stale'] and not updated['proposals']
    assert {n['id'] for n in s['nodes']}.isdisjoint({n['id'] for n in updated['nodes']})
