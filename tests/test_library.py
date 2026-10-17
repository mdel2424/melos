"""Real file and API contracts for large, incremental local libraries."""
import hashlib
import json
from pathlib import Path
from threading import Event
import time
import wave

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from mutagen.id3 import APIC, TIT2, TPE1
from mutagen.wave import WAVE

from melos.audio import SegmentConfig, decode, decode_windows, encode_library, feature_matrix, segments, unit
from melos.catalog import Catalog, assets, entities, feature_sets, features, feedback, jobs, library_files, stable_id
from melos.config import Settings
from melos.jobs import JobManager
from melos.language import OpenRouter, ProviderError, SearchPlan
from melos.library import browse, scan_library
from melos.web import create_app


def recording(path, frequency=130, title='A song', credit='Archive account', seconds=2):
    rate=8000
    samples=(np.sin(np.arange(round(rate*seconds))*2*np.pi*frequency/rate)*16000).astype('<i2')
    with wave.open(str(path),'wb') as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(rate);f.writeframes(samples.tobytes())
    audio=WAVE(path);audio.add_tags();audio.tags.add(TIT2(encoding=3,text=[title]));audio.tags.add(TPE1(encoding=3,text=[credit]))
    audio.tags.add(APIC(encoding=3,mime='image/png',type=3,data=b'fixture artwork'))
    audio.save()
    return path


@pytest.fixture
def local(tmp_path):
    root=tmp_path/'music';root.mkdir()
    settings=Settings('sqlite://',tmp_path/'artifacts',tmp_path/'models')
    settings.artifacts.mkdir()
    return Catalog(settings.database_url),settings,root


def test_scan_reads_wav_artwork_safely_deduplicates_and_preserves_sources(local):
    cat,_,root=local
    a=recording(root/'a.wav',title='100% real_sound');b=root/'b.wav';b.write_bytes(a.read_bytes())
    before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (a,b)}
    (root/'outside-link.wav').symlink_to(a)
    first=scan_library(cat,root);old=cat.stats();second=scan_library(cat,root)
    assert first['imported']==2 and second['cached']==2 and second['imported']==0
    assert cat.stats()==old and len(cat.rows(assets))==1
    assert cat.rows(entities,kind='credit')[0]['name']=='Archive account'
    assert cat.performers(cat.rows(assets)[0]['recording_id'])==[] and cat.rows(feedback)==[]
    assert before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (a,b)}
    assert browse(cat,q='100%')['total']==1 and browse(cat,q='_sound')['total']==1
    assert browse(cat,q='100_not_real')['total']==0


def test_changed_missing_and_restored_copies_do_not_serve_stale_audio(local):
    cat,settings,root=local
    path=recording(root/'track.wav');scan_library(cat,root)
    old=cat.rows(assets)[0];old_bytes=path.read_bytes()
    client=TestClient(create_app(settings,cat),base_url='http://localhost')
    assert client.get('/api/audio/'+old['id'],headers={'Range':'bytes=0-15'}).status_code==206
    recording(path,frequency=440)
    assert client.get('/api/audio/'+old['id']).status_code==409
    scan_library(cat,root)
    assert cat.get(assets,old['id'])['data']['availability']=='unavailable'
    assert browse(cat)['total']==1
    assert client.get('/api/audio/'+old['id']).status_code==404
    path.unlink();scan_library(cat,root)
    assert browse(cat)['total']==0
    restored=root/'restored.wav';restored.write_bytes(old_bytes);scan_library(cat,root)
    assert browse(cat)['total']==1
    result=client.get('/api/audio/'+old['id'],headers={'Range':'bytes=0-15'})
    assert result.status_code==206 and result.content==old_bytes[:16] and result.headers['content-type']=='audio/wav'


def test_one_bad_file_does_not_abort_scan_and_recovers_when_completed(local):
    cat,_,root=local
    recording(root/'ok.wav');bad=root/'partial.mp3';bad.write_bytes(b'')
    first=scan_library(cat,root)
    assert first['failed']==1 and first['imported']==1 and browse(cat)['total']==1
    bad.unlink();recording(root/'repaired.wav',frequency=220)
    second=scan_library(cat,root)
    assert second['failed']==0 and second['cached']==1 and second['missing']==1 and browse(cat)['total']==2


def test_seek_windows_match_full_decode_without_changing_file(local):
    _,_,root=local;path=recording(root/'passages.wav',seconds=4.5)
    config=SegmentConfig(count=3,seconds=1)
    windows,starts=decode_windows(path,8000,config)
    reference,expected=segments(decode(path,8000),8000,config)
    assert starts==pytest.approx(expected,abs=1/8000)
    for actual,full in zip(windows,reference):
        assert actual.shape==(8000,) and np.allclose(actual,full,atol=.001)


class SmallEncoder:
    repo='fixture/isolated';revision='fixture';sample_rate=8000;dependencies={}
    def __init__(self,*args,**kwargs):pass
    def audio(self,windows):
        return unit([[float(np.mean(w*w))+.01,float(np.std(w))+.03] for w in windows])


def test_indexing_publishes_valid_partial_work_and_resumes_new_files(local,monkeypatch):
    cat,settings,root=local
    for i in range(4):recording(root/f'{i}.wav',frequency=130+i*60,credit=f'Credit {i}')
    scan_library(cat,root)
    monkeypatch.setattr('melos.audio.AudioBackend',SmallEncoder)
    monkeypatch.setattr('melos.audio.representation_health',lambda *a:{'passed':True})
    initial=encode_library(cat,settings,limit=2,config=SegmentConfig(1,1))
    assert len(initial['encoded'])==2 and len(cat.rows(feature_sets,active=True))==1
    assert len(feature_matrix(cat,'clap')[0])==2
    assert browse(cat,encoded=True)['total']==2 and browse(cat,encoded=False)['total']==2
    resumed=encode_library(cat,settings,limit=2,config=SegmentConfig(1,1))
    assert len(resumed['encoded'])==2 and len(resumed['cached'])==2
    assert len(feature_matrix(cat,'clap')[0])==4
    assert len(cat.rows(features))==4


def test_artist_assignment_is_explicit_atomic_and_not_a_like(local):
    cat,settings,root=local;recording(root/'song.wav');scan_library(cat,root)
    track=browse(cat)['items'][0];client=TestClient(create_app(settings,cat),base_url='http://localhost')
    assert client.get('/api/library/recordings/'+track['id']).json()['id']==track['id']
    assert client.get('/api/library/recordings/missing').status_code==404
    body={'recording_ids':[track['id'],'nonexistent'],'artist_name':'Actual performer'}
    assert client.post('/api/library/performer',json=body).status_code==400
    assert cat.rows(entities,kind='artist')==[]
    body['recording_ids']=[track['id']]
    result=client.post('/api/library/performer',json=body)
    assert result.status_code==200 and cat.performers(track['id'])==[result.json()['artist_id']]
    assert browse(cat)['items'][0]['artists']==['Actual performer'] and cat.rows(feedback)==[]


def test_jobs_pause_resume_and_recover_interrupted_status(local,monkeypatch):
    cat,settings,_=local
    entered=Event()
    def encode(*args,progress=None,cancelled=None,**kwargs):
        entered.set()
        progress({'stage':'encode','completed':1,'total':3})
        while not cancelled():time.sleep(.005)
        return {'encoded':['one'],'cached':[],'failures':[]}
    monkeypatch.setattr('melos.audio.encode_library',encode)
    manager=JobManager(settings,cat);row=manager.start('encode',{'backend':'clap'})
    assert entered.wait(3)
    queued=manager.start('encode',{'backend':'clap','priority_ids':['urgent'],'limit':1})
    assert queued['queued'] and json.loads((settings.artifacts/'priority-clap.json').read_text())==['urgent']
    with pytest.raises(ValueError,match='already running'):manager.start('encode',{'backend':'muq-mulan'})
    manager.cancel(row['id']);manager.thread.join(3)
    assert cat.get(jobs,row['id'])['status']=='paused'
    cat.execute(jobs.update().where(jobs.c.id==row['id']).values(status='running'))
    recovered=JobManager(settings,cat)
    assert recovered.list()[0]['status']=='interrupted'
    with pytest.raises(ValueError,match='readable'):recovered.start('scan',{'root':''})


def test_provider_credit_error_is_actionable_and_can_be_bypassed(local):
    cat,settings,root=local
    recording(root/'song.wav');scan_library(cat,root)
    configured=Settings(settings.database_url,settings.artifacts,settings.model_cache,'test-secret','provider/model')
    adapter=OpenRouter(configured,httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(402,text='test-secret'))))
    client=TestClient(create_app(configured,cat,provider=adapter),base_url='http://localhost')
    result=client.post('/api/search',json={'request':{'mode':'audio'},'text':'test request'})
    assert result.status_code==400 and 'credits' in result.json()['detail'] and 'test-secret' not in result.text
    assert 'credits' in client.get('/api/status').json()['language']['error']
    result=client.post('/api/search',json={'request':{'mode':'audio'},'text':'ignored','use_language':False})
    assert result.status_code==400 and 'credits' not in result.json()['detail'] and 'sound branch' in result.json()['detail']


def test_bounded_context_enrichment_is_cached_and_never_verifies_uploader(local,monkeypatch,tmp_path):
    from melos.sources import enrich_library
    from melos.catalog import links,relations
    cat,settings,root=local;recording(root/'song.wav',credit='Seed');scan_library(cat,root)
    config=tmp_path/'source-config';(config/'config').mkdir(parents=True)
    (config/'config/pilot-artists.json').write_text(json.dumps({'artists':[{'id':'seed','source_name':'Seed','interest':'one','anchor':True}]}))
    monkeypatch.setattr('melos.sources.ROOT',config)
    monkeypatch.setattr('melos.sources.load_api_key',lambda p:'fixture-key')
    monkeypatch.setattr('melos.sources.time.sleep',lambda s:None)
    calls=[]
    def fetcher(key,method,params):
        calls.append((method,params))
        if method=='artist.getSimilar':return {'similarartists':{'artist':[{'name':'Neighbor','match':'0.9','url':'https://www.last.fm/music/Neighbor'}]}}
        return {'toptracks':{'track':[{'name':'Entry song','url':'https://www.last.fm/music/'+params['artist']+'/_/Entry+song'}]}}
    result=enrich_library(cat,settings,limit=1,fetcher=fetcher)
    assert result['requests']==3 and len(calls)==3
    assert len(cat.rows(relations,kind='lastfm_artist_similarity'))==1
    assert cat.rows(links,role='performer')[0]['status']=='proposed'
    assert cat.performers(cat.rows(assets)[0]['recording_id'])==[] and cat.rows(feedback)==[]
    before=cat.stats();calls.clear();result=enrich_library(cat,settings,limit=1,fetcher=fetcher)
    assert result['requests']==0 and calls==[] and cat.stats()==before


def test_one_changed_source_does_not_hide_other_valid_embeddings(local,monkeypatch):
    cat,settings,root=local
    for i in range(3):recording(root/f'{i}.wav',credit=f'Credit {i}')
    scan_library(cat,root)
    (root/'0.wav').write_bytes(b'incomplete replacement')
    monkeypatch.setattr('melos.audio.AudioBackend',SmallEncoder)
    monkeypatch.setattr('melos.audio.representation_health',lambda *a:{'passed':True})
    result=encode_library(cat,settings,config=SegmentConfig(1,1))
    assert len(result['failures'])==1 and len(result['encoded'])==2
    assert len(feature_matrix(cat,'clap')[0])==2 and cat.rows(feature_sets,active=True)


def test_local_mode_keeps_configured_key_but_never_calls_provider(local):
    from dataclasses import replace
    _,settings,_=local
    configured=replace(settings,openrouter_key='preserved-key',openrouter_model='fixture/model',language_enabled=False)
    def unexpected(request):raise AssertionError('A provider call was made in local mode')
    adapter=OpenRouter(configured,httpx.Client(transport=httpx.MockTransport(unexpected)))
    assert adapter.configured is False
    with pytest.raises(ProviderError,match='local mode'):adapter.structured(SearchPlan,'system',{})
    assert adapter.settings.openrouter_key=='preserved-key'


def test_audio_benchmark_matches_candidate_access_and_bounds_query_budget(local):
    from melos.evaluation import audio_benchmark
    cat,settings,root=local
    for i in range(4):recording(root/f'{i}.wav',frequency=100+i*35,credit=f'Credit {i}')
    scan_library(cat,root)
    rows=cat.rows(assets)
    vectors=unit([[1,.2],[.2,1],[-.3,1],[1,-.5]])
    for backend,count in [('clap',4),('muq-mulan',3)]:
        for i,asset in enumerate(rows[:count]):
            path=settings.artifacts/f'{backend}-{i}.npz';np.savez(path,pooled=vectors[i],segments=vectors[i][None,:])
            cat.add(features,{'id':stable_id(backend,i),'entity_id':asset['recording_id'],'branch':'audio','model':backend,
                'revision':'isolated','config_hash':'isolated','path':str(path),'data':{}})
    report=audio_benchmark(cat,settings,k=2,max_queries=1)
    assert report['candidate_policy']=='shared encoded catalog' and report['mean_backend_neighbor_overlap']==1
    assert report['backends']['clap']['coverage']==4 and report['backends']['muq-mulan']['coverage']==3
    for result in report['backends'].values():
        assert result['evaluated_candidates']==3 and result['query_count']==1 and len(result['queries'])==1
    assert report['quality_winner'] is None and cat.rows(feedback)==[]


def test_local_date_tag_does_not_become_a_verified_release_year(local):
    from mutagen.id3 import TDRC
    cat,_,root=local;path=recording(root/'upload.wav')
    audio=WAVE(path);audio.tags.add(TDRC(encoding=3,text=['2025']));audio.save()
    scan_library(cat,root)
    data=cat.rows(entities,kind='recording')[0]['data']
    assert data['source_year']==2025 and data['release_year'] is None
