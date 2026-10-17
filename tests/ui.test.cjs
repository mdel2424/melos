// DOM unit tests with mocked APIs; these do not replace a visual browser check.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');
const {randomUUID}=require('node:crypto');
const {JSDOM}=require('jsdom');
const html=readFileSync('melos/static/index.html','utf8');
const script=readFileSync('melos/static/app.js','utf8');
const tick=()=>new Promise(resolve=>setTimeout(resolve,10));
async function until(fn){for(let i=0;i<100;i++){if(fn())return;await tick();}assert.fail('DOM condition did not settle');}
const seed={id:'seed',asset_id:'asset-seed',name:'A song <img src=x onerror=alert(1)>',credits:['Archive <script>'],artists:[],artist_ids:[],encoded:true,available:true,duration:120};
const candidate={id:'other',kind:'recording',name:'Another song',artists:[],artist_ids:[],recording_id:'other',asset_id:'asset-other',source_credits:['A source credit'],source_urls:[],url:null,entry_url:null,coverage:{audio:true,context:false,performer:false},branches_used:{audio:true,context:false},familiar_at_presentation:false,exposure_count_lower_bound:0,scores:{sound:1,context:null},raw_scores:{sound_cosine:.8},paths:[],joint_score:1};
async function app({configured=false,creditFailure=false}={}){
  const dom=new JSDOM(html,{url:'http://localhost/',runScripts:'outside-only',pretendToBeVisual:true});const w=dom.window;
  Object.defineProperty(w.crypto,'randomUUID',{value:randomUUID});
  w.scrollTo=()=>{};w.setInterval=()=>0;
  w.HTMLMediaElement.prototype.play=()=>Promise.resolve();w.HTMLMediaElement.prototype.pause=()=>{};
  w.HTMLDialogElement.prototype.showModal=function(){this.open=true;};w.HTMLDialogElement.prototype.close=function(){this.open=false;};
  const calls=[];let failed=false;
  const status={catalog:{assets:2},active_audio_coverage:{clap:2},language:{enabled:configured,configured,model:'fixture/model',error:null},library:{failed:0,roots:[{path:'/fixture/music'}]},jobs:[],context:{lastfm_configured:false,verified_performers:0},affect_labeled_recordings:0};
  const response=(body,ok=true)=>({ok,json:async()=>structuredClone(body)});
  w.fetch=async(path,options={})=>{const body=options.body?JSON.parse(options.body):undefined;calls.push({path,body});
    if(path==='/api/status')return response({...status,language:{...status.language,error:failed?'OpenRouter needs credits':null}});
    if(path.startsWith('/api/library/recordings/'))return response(seed);
    if(path.startsWith('/api/library?')){const q=new URL(path,'http://localhost').searchParams.get('q')||'';const items=!q||seed.name.includes(q)?[seed]:[];return response({items,total:items.length,has_more:false});}
    if(path==='/api/search'){if(creditFailure&&!failed){failed=true;return response({detail:'OpenRouter needs credits'},false);}return response({run_id:'run-one',items:[candidate],warnings:[],versions:{weights:[1,0]}});}
    if(path==='/api/feedback')return response({id:'event-one'});
    if(path.startsWith('/api/feedback?'))return response([]);
    if(path==='/api/library/performer')return response({artist_id:'confirmed-artist'});
    if(path==='/api/jobs')return response({status:'running'});
    if(path.startsWith('/api/entities'))return response([]);
    throw new Error('Unexpected mocked request '+path);
  };
  w.eval(script);await until(()=>w.document.querySelector('.seed-option'));
  return {w,d:w.document,calls,close:async()=>{await tick();await tick();dom.window.close();}};
}

test('initial flow is searchable, keyboard-native, and escapes source text',async()=>{const a=await app();try{
  assert.equal(a.d.querySelectorAll('img').length,0);
  assert.match(a.d.getElementById('language-state').textContent,/Local mode/);
  assert.equal(a.d.getElementById('search-button').disabled,true);
  a.d.querySelector('.seed-option').click();
  assert.equal(a.d.getElementById('selected-seed').hidden,false);
  assert.equal(a.d.getElementById('search-button').disabled,false);
  assert.match(a.d.getElementById('selected-seed').textContent,/Source credit/);
  assert.equal(a.d.getElementById('artist-query').value,'');
  assert.equal(a.d.querySelectorAll('#selected-seed img').length,0);
  a.d.getElementById('mode').value='joint';a.d.getElementById('mode').dispatchEvent(new a.w.Event('change'));
  assert.equal(a.d.getElementById('search-button').disabled,true);
  assert.equal(a.d.getElementById('artist-control').hidden,false);
}finally{await a.close();}});

test('feedback requires listening and retains presentation scope after controls change',async()=>{const a=await app();try{
  a.d.querySelector('.seed-option').click();
  a.d.getElementById('search-form').dispatchEvent(new a.w.Event('submit',{cancelable:true}));
  await until(()=>a.d.querySelector('.card'));
  const b=[...a.d.querySelectorAll('.main-actions button')].find(e=>e.textContent==='Sound works');
  assert.equal(b.disabled,true);
  const heard=a.d.querySelector('.listened-label input');heard.checked=true;heard.dispatchEvent(new a.w.Event('change'));
  assert.equal(b.disabled,false);
  a.d.getElementById('interest').value='underground_rap';
  a.d.getElementById('new-session').click();b.click();
  await until(()=>a.calls.some(c=>c.path==='/api/feedback'));
  const body=a.calls.find(c=>c.path==='/api/feedback').body;
  assert.equal(body.interest,'all');assert.equal(body.run_id,'run-one');assert.equal(body.payload.listened,true);
  assert.equal(body.session_id,a.calls.find(c=>c.path==='/api/search').body.request.session_id);
}finally{await a.close();}});

test('credit failure leaves a clear, usable local-search path',async()=>{const a=await app({configured:true,creditFailure:true});try{
  a.d.querySelector('.seed-option').click();a.d.getElementById('prompt').value='hazy vocals';
  a.d.getElementById('search-form').dispatchEvent(new a.w.Event('submit',{cancelable:true}));
  await until(()=>a.d.getElementById('language-state').textContent.includes('credits'));
  assert.equal(a.d.getElementById('use-language').checked,false);
  await until(()=>!a.d.getElementById('search-button').disabled);
  a.d.getElementById('search-form').dispatchEvent(new a.w.Event('submit',{cancelable:true}));await until(()=>a.d.querySelector('.card'));
  const requests=a.calls.filter(c=>c.path==='/api/search');
  assert.equal(requests[1].body.use_language,false);assert.equal(requests[1].body.request.sound_description,'hazy vocals');
}finally{await a.close();}});

test('library browsing and explicit artist check do not manufacture familiarity',async()=>{const a=await app();try{
  a.d.querySelector('[data-tab=library]').click();await until(()=>a.d.querySelector('.library-track'));
  assert.equal(a.d.getElementById('library').hidden,false);
  [...a.d.querySelectorAll('.track-actions button')].find(b=>b.textContent==='Check artist').click();
  assert.equal(a.d.getElementById('artist-dialog').open,true);
  a.d.getElementById('performer-name').value='Actual performer';
  a.d.getElementById('artist-form').dispatchEvent(new a.w.Event('submit',{cancelable:true}));
  await until(()=>!a.d.getElementById('artist-dialog').open);
  assert.deepEqual(a.calls.find(c=>c.path==='/api/library/performer').body.recording_ids,['seed']);
  assert.equal(a.calls.some(c=>c.path==='/api/feedback'),false);
}finally{await a.close();}});
