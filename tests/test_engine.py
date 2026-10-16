"""Adversarial contracts; synthetic vectors/labels stay in isolated fixtures."""

import json
from pathlib import Path

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from melos.audio import SegmentConfig, segments, unit
from melos.catalog import Catalog, assets, entities, evidence, features, feature_sets, feedback, links, reviews, runs, stable_id
from melos.config import Settings
from melos.context import Graph, node_inputs, split_edges
from melos.evaluation import grouped_holdout, outcome_report
from melos.ingest import import_audio, import_history
from melos.language import OpenRouter, ProviderError, SearchPlan
from melos.preferences import applicable, correct_feedback, familiar_artists, learned_weights, record_feedback
from melos.retrieval import Retriever, joint_inner_product
from melos.web import create_app


@pytest.fixture
def engine(tmp_path):
    settings = Settings("sqlite://", tmp_path, tmp_path / "models")
    cat = Catalog(settings.database_url)
    ev = cat.observe("fixture", "isolated test data", {"synthetic": True})
    artists, recordings = [], []
    vectors = unit([[1.,0.], [.98,.2], [.2,.98], [.7,.7]])
    for i in range(4):
        artist = cat.entity("artist", "fixture", str(i), f"Artist {i}", {"pilot_id": str(i)})
        rec = cat.entity("recording", "fixture", str(i), f"Track {i}")
        artists.append(artist); recordings.append(rec)
        cat.propose(rec, artist, "performer", ev, "Synthetic fixture performer", status="verified")
        path = tmp_path / f"{i}.npz"
        np.savez(path, pooled=vectors[i], segments=vectors[i][None,:])
        cat.add(features, {"id": stable_id(i), "entity_id": rec, "branch":"audio", "model":"clap", "revision":"fixture", "config_hash":"fixture", "path":str(path), "data":{}})
        cat.add(assets, {"id":str(i), "recording_id":rec, "sha256":str(i), "path":str(tmp_path / f"{i}.mp3"), "data":{}})
    for i, weight in [(1,.1),(2,.95),(3,.7)]:
        cat.relate(artists[0],artists[i],"lastfm_artist_similarity",ev,weight=weight)
    request = {"seed_recording_ids":[recordings[0]], "seed_artist_ids":[artists[0]], "discovery":0, "exploration":0}
    return cat, settings, Retriever(cat,settings), artists, recordings, request


def test_joint_score_can_find_compromise_absent_from_each_top_one():
    matrix = np.eye(3, dtype=np.float32)
    a, c = np.array([1,.2,.7]), np.array([.2,1,.7])
    score = joint_inner_product(matrix,matrix,a,c,[.5,.5],[{"center":0,"scale":1}]*2)
    assert a.argmax()==0 and c.argmax()==1 and score.argmax()==2


def test_retriever_scores_all_candidates_and_finds_compromise(engine,monkeypatch):
    import melos.retrieval as module
    _,_,retriever,_,recordings,request=engine
    monkeypatch.setattr(module,'calibration',lambda matrix:{'center':0.,'scale':1.,'method':'test-identity'})
    result=retriever.search({**request,'sound_weight':.5},persist=False)
    assert result['items'][0]['id']==recordings[3]


def test_segment_query_respects_feedback_shift(engine):
    cat,_,retriever,_,recordings,request=engine
    query={**request,'mode':'audio','aggregation':'segment'}
    first=retriever.search(query)
    old=next(i for i in first['items'] if i['id']==recordings[2])['scores']['sound']
    record_feedback(cat,'rating',{'entity_id':recordings[2],'dimension':'sound','value':1,'listened':True},first['run_id'])
    later=retriever.search(query,persist=False)
    assert next(i for i in later['items'] if i['id']==recordings[2])['scores']['sound']>old


def test_audio_only_does_not_depend_on_context_model_or_train_fusion(engine):
    cat,_,retriever,_,recordings,request=engine
    run=retriever.search({**request,'mode':'audio','context_backend':'learned'})
    record_feedback(cat,'pairwise',{'winner':recordings[2],'loser':recordings[1],'listened':True},run['run_id'])
    weights,state=learned_weights(applicable(cat,'all','default'))
    assert weights==pytest.approx([.65,.35]) and state['comparisons']==0


def test_repeated_source_observations_do_not_multiply_graph_endorsements():
    cat=Catalog('sqlite://');a=cat.entity('artist','test','a','A');b=cat.entity('artist','test','b','B')
    old=cat.observe('lastfm','old',{},'2026-01-01');new=cat.observe('lastfm','new',{},'2026-02-01')
    cat.relate(a,b,'lastfm_artist_similarity',old,weight=.3)
    cat.relate(a,b,'lastfm_artist_similarity',new,weight=.7)
    graph=Graph(cat)
    assert len(graph.edges)==1 and graph.edges[0]['weight']==.7
    assert set(graph.edges[0]['evidence_ids'])=={old,new}


def test_explicit_controls_change_exact_joint_retrieval(engine):
    _,_,retriever,_,recordings,request = engine
    sound = retriever.search({**request,"sound_weight":1},persist=False)
    context = retriever.search({**request,"sound_weight":0},persist=False)
    assert sound["items"][0]["id"]==recordings[1]
    # Artist-level context candidates are valid when sound is explicitly zero.
    assert context["items"][0]["name"] in {"Artist 2", "Track 2"}


def test_missing_performer_is_not_fabricated_context(engine):
    cat,_,retriever,_,recordings,request=engine
    link=cat.rows(links,source_id=recordings[1],role="performer")[0]
    cat.review(link["id"],"proposed","Undo fixture link")
    complete=retriever.search(request,persist=False)
    assert recordings[1] not in [item["id"] for item in complete["items"]]
    available=retriever.search({**request,"coverage":"available"},persist=False)
    item=next(item for item in available["items"] if item["id"]==recordings[1])
    assert item["scores"]["context"] is None and not item["coverage"]["performer"]


def test_feedback_requires_real_listening_and_a_presented_item(engine):
    cat,_,retriever,_,recordings,request=engine
    run=retriever.search(request)
    with pytest.raises(ValueError,match="listened"):
        record_feedback(cat,"rating",{"entity_id":recordings[1],"dimension":"sound","value":1},run["run_id"])
    with pytest.raises(ValueError,match="not in this presentation"):
        record_feedback(cat,"rating",{"entity_id":recordings[0],"dimension":"sound","value":1,"listened":True},run["run_id"])
    assert cat.rows(feedback)==[]


def test_scoped_query_update_changes_next_retrieval_and_undo_replays(engine):
    cat,_,retriever,_,recordings,request=engine
    query={**request,"mode":"audio","session_id":"one"}
    first=retriever.search(query)
    score=next(i for i in first["items"] if i["id"]==recordings[2])["scores"]["sound"]
    event=record_feedback(cat,"rating",{"entity_id":recordings[2],"dimension":"sound","value":1,"listened":True},first["run_id"],session_id="one")
    changed=retriever.search(query,persist=False)
    assert next(i for i in changed["items"] if i["id"]==recordings[2])["scores"]["sound"]>score
    other=retriever.search({**query,"session_id":"two"},persist=False)
    assert next(i for i in other["items"] if i["id"]==recordings[2])["scores"]["sound"]==pytest.approx(score)
    correct_feedback(cat,event,False)
    restored=retriever.search(query,persist=False)
    assert next(i for i in restored["items"] if i["id"]==recordings[2])["scores"]["sound"]==pytest.approx(score)


def test_pairwise_model_uses_frozen_scores_and_never_overrides_controls(engine):
    cat,_,retriever,_,recordings,request=engine
    run=retriever.search(request)
    event=record_feedback(cat,"pairwise",{"winner":recordings[2],"loser":recordings[1],"listened":True},run["run_id"])
    row=cat.get(feedback,event)
    assert row["payload"]["delta"][0]<0 and row["payload"]["delta"][1]>0
    weights,_=learned_weights(applicable(cat,"all","default"))
    assert weights[1]>.35
    controlled=retriever.search({**request,"sound_weight":.8},persist=False)
    assert controlled["versions"]["weights"]==pytest.approx([.8,.2])
    assert cat.get(runs,run["run_id"])["versions"]["weights"]==pytest.approx([.65,.35])


def test_like_establishes_familiarity_after_presentation_and_is_reversible(engine):
    cat,_,retriever,artists,recordings,request=engine
    run=retriever.search(request)
    event=record_feedback(cat,"like",{"entity_id":recordings[1],"listened":True},run["run_id"])
    assert artists[1] in familiar_artists(cat)
    assert recordings[1] not in [item["id"] for item in retriever.search(request,persist=False)["items"]]
    old=cat.get(runs,run["run_id"])
    assert next(item for item in old["slate"] if item["id"]==recordings[1])["familiar_at_presentation"] is False
    assert outcome_report(cat)["confirmed_liked_artists_not_confirmed_familiar_at_presentation"]==1
    correct_feedback(cat,event,False)
    assert artists[1] not in familiar_artists(cat)


def test_familiar_is_not_negative_preference(engine):
    cat,_,_,artists,_,_=engine
    record_feedback(cat,"familiar",{"artist_ids":[artists[1]],"familiar":True},scope="global")
    weights,state=learned_weights(applicable(cat,"all","default"))
    assert weights==pytest.approx([.65,.35]) and state["comparisons"]==0


def test_identity_cycle_conflict_and_review_rollback(engine):
    cat,_,_,artists,_,_=engine
    ev=cat.observe("fixture","ids",{})
    a=cat.propose(artists[0],artists[1],"identity",ev,"test")
    b=cat.propose(artists[1],artists[0],"identity",ev,"test")
    c=cat.propose(artists[0],artists[2],"identity",ev,"test")
    cat.review(a,"verified","reviewed")
    before=len(cat.rows(reviews))
    with pytest.raises(ValueError,match="cyclic"):
        cat.review(b,"verified","must fail")
    with pytest.raises(ValueError,match="conflicting"):
        cat.review(c,"verified","must fail")
    assert len(cat.rows(reviews))==before and cat.get(links,b)["status"]=="proposed"
    cat.review(a,"rejected","correction")
    assert cat.resolve(artists[0])==artists[0]


def test_holdout_bundles_reverse_and_alternate_attribution_edges():
    edges=[]
    for i in range(100):
        edges.extend([{"id":f"a{i}","head":str(i),"tail":f"r{i}","kind":"artist_has_recording"},
                      {"id":f"b{i}","head":f"r{i}","tail":str(i),"kind":"credited_to"}])
    train,heldout=split_edges(edges)
    def pairs(rows): return {tuple(sorted((row["head"],row["tail"]))) for row in rows}
    assert heldout and train and not pairs(train)&pairs(heldout)
    nodes=[{"id":str(i),"kind":"artist","namespace":"fixture"} for i in range(3)]
    x=node_inputs(nodes,[])
    assert np.isfinite(x).all()


def test_grouped_holdout_keeps_whole_artists_together():
    rows=[{"artist":str(i//3),"recording":i} for i in range(30)]
    train,heldout=grouped_holdout(rows,"artist")
    assert not {r["artist"] for r in train}&{r["artist"] for r in heldout}


def test_short_audio_has_one_deterministic_padded_window():
    windows,starts=segments(np.ones(100,dtype=np.float32),100,SegmentConfig(3,2))
    assert starts==[0] and len(windows)==1 and len(windows[0])==200
    assert np.array_equal(windows[0][:100],np.ones(100)) and np.all(windows[0][100:]==0)


def test_encoder_health_detects_collapsed_outputs():
    from melos.audio import representation_health
    class Collapsed:
        def audio(self,windows): return np.tile(unit([1.,1.]),(len(windows),1))
    assert representation_health(Collapsed(),np.ones(100,dtype=np.float32))['passed'] is False


def test_snapshot_exposure_does_not_become_like(tmp_path):
    cat=Catalog("sqlite://")
    item={"method":"user.getTopArtists","params":{"period":"overall"},"fetched_at":"fixed","response":{"topartists":{"artist":[{"name":"Known by plays only","playcount":"100"}]}}}
    (tmp_path/"artists_overall.json").write_text(json.dumps(item))
    import_history(cat,tmp_path); before=cat.stats(); import_history(cat,tmp_path)
    assert cat.stats()==before and familiar_artists(cat)==set()


def test_audio_import_retains_uploader_credit_and_rejects_path_escape(tmp_path):
    cat=Catalog("sqlite://")
    (tmp_path/"summary.json").write_text(json.dumps({"library":str(tmp_path),"completed_at":"fixed"}))
    row={"relative_path":"file.mp3","sha256":"a"*64,"tags":{"artist":["Archive uploader"],"title":["Unresolved demo"]}}
    (tmp_path/"files.jsonl").write_text(json.dumps(row)+'\n')
    import_audio(cat,tmp_path); before=cat.stats(); import_audio(cat,tmp_path)
    assert cat.stats()==before
    assert cat.performers(cat.rows(assets)[0]["recording_id"])==[]
    assert cat.rows(entities,kind="credit")[0]["name"]=="Archive uploader"
    row["relative_path"]="../escape.mp3"; (tmp_path/"files.jsonl").write_text(json.dumps(row))
    with pytest.raises(ValueError,match="escapes"):
        import_audio(cat,tmp_path)


def test_openrouter_contract_and_model_output_validation(tmp_path):
    settings=Settings("sqlite://",tmp_path,tmp_path, "test-secret","provider/model")
    expected={"seed_artist_ids":[],"seed_recording_ids":[],"sound_description":"soft drums","relation_weights":[],"rationale":"listener request"}
    def handler(req):
        assert str(req.url)=="https://openrouter.ai/api/v1/chat/completions"
        assert req.headers["Authorization"]=="Bearer test-secret"
        body=json.loads(req.content)
        assert body["response_format"]["json_schema"]["strict"] is True
        return httpx.Response(200,json={"choices":[{"message":{"content":json.dumps(expected)}}],"model":"provider/model"})
    adapter=OpenRouter(settings,httpx.Client(transport=httpx.MockTransport(handler)))
    plan,_=adapter.structured(SearchPlan,"system",{})
    assert plan.sound_description=="soft drums"
    bad=OpenRouter(settings,httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(200,json={"choices":[{"message":{"content":'{}'}}]}))))
    with pytest.raises(ProviderError,match="required schema"):
        bad.structured(SearchPlan,"system",{})


def test_provider_errors_do_not_echo_credentials(tmp_path):
    settings=Settings("sqlite://",tmp_path,tmp_path,"secret-value","model")
    adapter=OpenRouter(settings,httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(401,text="secret-value"))))
    with pytest.raises(ProviderError) as exc:
        adapter.structured(SearchPlan,"system",{})
    assert "secret-value" not in str(exc.value)


def test_language_plan_rejects_invented_entity_ids(engine):
    cat,settings,_,_,_,request=engine
    configured=Settings(settings.database_url,settings.artifacts,settings.model_cache,"test","test")
    result={"seed_artist_ids":["invented"],"seed_recording_ids":[],"sound_description":"","relation_weights":[],"rationale":""}
    provider=OpenRouter(configured,httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(200,json={"choices":[{"message":{"content":json.dumps(result)}}]}))))
    with pytest.raises(ProviderError,match="outside"):
        provider.plan(cat,"help me",request)


def test_local_api_search_errors_and_cross_origin_writes(engine):
    cat,settings,_,_,_,request=engine
    client=TestClient(create_app(settings,cat),base_url="http://localhost")
    assert client.get('/').status_code==200
    assert client.get('/api/status').json()['language']['configured'] is False
    result=client.post('/api/search',json={"request":request})
    assert result.status_code==200 and result.json()['items']
    blocked=client.post('/api/search',json={"request":request},headers={"Origin":"https://unrelated.example"})
    assert blocked.status_code==403
    assert client.get('/api/audio/../../etc/passwd').status_code==404
    assert client.post('/api/search',json={"request":request,"text":"a natural request"}).status_code==400


def test_era_filter_does_not_invent_release_dates(engine):
    _,_,retriever,_,_,request=engine
    result=retriever.search({**request,"era_min":2000,"era_max":2010},persist=False)
    assert result['items']==[]


def test_promotion_is_a_reversible_signal_and_keeps_candidate_eligible(engine):
    cat,_,retriever,_,recordings,request=engine
    original=retriever.search(request)
    event=record_feedback(cat,'promotion',{'entity_id':recordings[1],'status':'reported_paid'},original['run_id'])
    result=retriever.search({**request,'promotion_weight':1},persist=False)
    item=next(item for item in result['items'] if item['id']==recordings[1])
    assert item['promotion']['status']=='reported_paid' and item['promotion']['signal']==.25
    correct_feedback(cat,event,False)
    restored=retriever.search(request,persist=False)
    assert next(item for item in restored['items'] if item['id']==recordings[1])['promotion']['status']=='unknown'


def test_affect_needs_real_labels_and_nontrivial_calibration(engine):
    from melos.affect import affect_model
    _,_,retriever,_,_,request=engine
    with pytest.raises(ValueError,match='listener-labeled'):
        retriever.search({**request,'affect_target':{'valence':0,'energy':0},'affect_weight':.2},persist=False)
    vectors={str(i):unit([i+1.,1.]) for i in range(8)}
    constant=[{'id':str(i),'kind':'affect','payload':{'entity_id':str(i),'valence':0.,'energy':0.}} for i in range(8)]
    predict,report=affect_model(constant,vectors)
    assert predict is None and report['ready'] is False


def test_active_feature_set_prevents_mixed_revision_search(engine):
    from melos.audio import feature_matrix
    cat,settings,_,_,recordings,_=engine
    row=cat.rows(features,model='clap')[0]
    cat.add(features,{**row,'id':'new-version','revision':'other','config_hash':'other'})
    with pytest.raises(ValueError,match='Multiple audio feature versions'):
        feature_matrix(cat,'clap')
    cat.add(feature_sets,{'id':'selected','model':'clap','revision':'fixture','config_hash':'fixture','active':True,'data':{},'created_at':'fixed'})
    rows,_,_=feature_matrix(cat,'clap')
    assert len(rows)==4 and {r['revision'] for r in rows}=={'fixture'}


def test_recurring_show_path_is_typed_and_does_not_create_a_clique():
    cat=Catalog('sqlite://'); ev=cat.observe('fixture','curation',{})
    a=cat.entity('artist','fixture','a','A');b=cat.entity('artist','fixture','b','B')
    tracks=[cat.entity('recording','fixture',str(i),str(i)) for i in range(2)]
    episodes=[cat.entity('episode','fixture',str(i),str(i)) for i in range(2)]
    host=cat.entity('curator','fixture','host','Host')
    for artist,track,episode in zip([a,b],tracks,episodes):
        cat.relate(artist,track,'artist_has_recording',ev)
        cat.relate(episode,track,'episode_contains_track',ev)
        cat.relate(episode,host,'curated_by',ev)
    graph=Graph(cat); scores,paths=graph.traverse([a],depth=6)
    assert b in scores and len(paths[b])==6
    assert not any(e['head']==a and e['tail']==b for e in graph.edges)
    assert {step['evidence_id'] for step in paths[b]}=={ev}


def test_expansion_is_cached_and_does_not_reclassify_exposure(engine,tmp_path,monkeypatch):
    from melos import sources
    cat,_,_,artists,_,_=engine
    # Force one explicit source request plan in this isolated test catalog.
    plan=[{'artist_id':artists[1],'name':'Artist 1','interest':'test'}]
    directory=tmp_path/'expansion'; directory.mkdir();(directory/'plan.json').write_text(json.dumps(plan))
    calls=[]
    monkeypatch.setattr(sources,'load_api_key',lambda path:'test-only')
    monkeypatch.setattr(sources.time,'sleep',lambda seconds:None)
    def fetch(key,method,params):
        calls.append(method)
        return {'toptracks':{'track':[{'name':'New track','url':'https://example.test/track'}]}} if method=='artist.getTopTracks' else {'similarartists':{'artist':[]}}
    monkeypatch.setattr(sources,'fetch',fetch)
    sources.extend_lastfm(cat,directory,1); stats=cat.stats()
    sources.extend_lastfm(cat,directory,1)
    assert calls==['artist.getTopTracks','artist.getSimilar'] and cat.stats()==stats
    assert familiar_artists(cat)==set()


def test_interest_memory_and_route_updates_do_not_leak_to_other_interests(engine):
    from melos.preferences import memory,path_weights
    cat,_,retriever,_,recordings,request=engine
    run=retriever.search(request)
    record_feedback(cat,'lesson',{'text':'Preserve the mood, try a different scene.'},scope='interest',interest='rap')
    record_feedback(cat,'rating',{'entity_id':recordings[1],'dimension':'explore','value':-1,'listened':True},run['run_id'],scope='interest',interest='rap')
    rap=applicable(cat,'rap','default');guitar=applicable(cat,'guitar','default')
    assert memory(rap) and not memory(guitar)
    assert path_weights(rap).get('lastfm_artist_similarity',1)<1 and path_weights(guitar)=={}


def test_structured_language_feedback_is_scoped_and_reversible(engine):
    cat,settings,retriever,_,recordings,request=engine
    run=retriever.search(request); item=next(i for i in run['items'] if i['id']==recordings[1])
    result={'lesson':'Energy works; seek different cultural connections for this session.','sound_rating':1,'context_rating':-1,'explore_rating':None,'familiar':None}
    config=Settings(settings.database_url,settings.artifacts,settings.model_cache,'test','test')
    provider=OpenRouter(config,httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'choices':[{'message':{'content':json.dumps(result)}}]}))))
    response=provider.interpret(cat,'Energy works but not the context',item,request,listened=True,run_id=run['run_id'],apply=True)
    events=[cat.get(feedback,event_id) for event_id in response['event_ids']]
    assert len(events)==3 and all(e['scope']=='session' for e in events)
    assert all(e['payload']['raw_text']=='Energy works but not the context' for e in events)
    for event in events: correct_feedback(cat,event['id'],False)
    assert applicable(cat,'all','different-session')==[]
