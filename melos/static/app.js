'use strict';
const $ = id => document.getElementById(id);
const state = {status:null, seed:null, artist:null, tab:'discover', run:null, items:[], request:null, comparison:null, libraryOffset:0, libraryPage:null, historyOffset:0, reviewOffset:0, artistTrack:null, searching:false, seedSequence:0, artistSequence:0, librarySequence:0};
let sessionId;
try { sessionId=localStorage.getItem('melos-session')||crypto.randomUUID(); localStorage.setItem('melos-session',sessionId); } catch { sessionId=crypto.randomUUID(); }
function node(tag,text,cls) { const e=document.createElement(tag); if(text!==undefined)e.textContent=text; if(cls)e.className=cls; return e; }
async function api(path,body,method='POST') {
  let response;
  try { response=await fetch(path,body===undefined?{}:{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}); }
  catch { throw new Error('Cannot reach Melos. Check that the local server is running, then try again.'); }
  let data;
  try { data=await response.json(); } catch { throw new Error('The server could not complete that request. Please try again.'); }
  if(!response.ok) throw new Error(typeof data.detail==='string'?data.detail:'Check the entered values and try again.');
  return data;
}
let toastTimer;
function toast(text,error=false) { $('toast').textContent=text; $('toast').hidden=false; $('toast').classList.toggle('error',error); clearTimeout(toastTimer); toastTimer=setTimeout(()=>$('toast').hidden=true,6000); }
function message(text,error=false) { $('notice').textContent=text; $('notice').className=error?'error':''; }
function button(text,action,cls='') { const b=node('button',text,cls); b.type='button'; b.addEventListener('click',async()=>{b.disabled=true;try{await action(b);}catch(e){toast(e.message,true);}finally{if(b.isConnected)b.disabled=false;}});return b; }
function details(label,value) { const e=node('details');e.append(node('summary',label),node('pre',JSON.stringify(value,null,2)));return e; }
function link(url,text) { const e=node('a',text);try{const u=new URL(url);if(!['http:','https:'].includes(u.protocol))return e;e.href=u.href;}catch{return e;}e.target='_blank';e.rel='noopener noreferrer';return e; }
function player(asset) { const a=node('audio');a.controls=true;a.preload='none';a.src='/api/audio/'+encodeURIComponent(asset);a.addEventListener('play',()=>document.querySelectorAll('audio').forEach(other=>{if(other!==a)other.pause();}));a.addEventListener('error',()=>toast('This file cannot be played in this browser. Try its source link or another recording.',true));return a; }
function duration(seconds) { if(!Number.isFinite(seconds))return '—';return Math.floor(seconds/60)+':'+String(Math.floor(seconds%60)).padStart(2,'0'); }
function debounce(fn,ms=230) { let timer;return(...args)=>{clearTimeout(timer);timer=setTimeout(()=>fn(...args).catch(e=>toast(e.message,true)),ms);}; }
function creditText(track) { return track.artists?.length?track.artists.join(' · '):track.credits?.length?'Source credit: '+track.credits.join(' · '):track.source_credits?.length?'Source credit: '+track.source_credits.join(' · '):'Performer not yet checked'; }
function showTab(name) {state.tab=name;document.querySelectorAll('.tab').forEach(e=>e.hidden=e.id!==name);document.querySelectorAll('nav button').forEach(b=>{const active=b.dataset.tab===name;b.classList.toggle('selected',active);if(active)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');});if(name==='library')loadLibrary().catch(e=>toast(e.message,true));if(name==='history'){state.historyOffset=0;loadHistory().catch(e=>toast(e.message,true));}}
async function seedSuggestions() {
  const seq=++state.seedSequence;
  const q=$('seed-query').value;
  let data=await api('/api/library?limit=8&backend='+$('audio-backend').value+'&q='+encodeURIComponent(q)+'&encoded=true');
  if(!data.items.length)data=await api('/api/library?limit=6&q='+encodeURIComponent(q));
  if(seq!==state.seedSequence)return;
  const list=$('seed-results');list.replaceChildren();
  if(state.seed&&!q.trim())return;
  for(const track of data.items){const b=button('',()=>selectSeed(track),'seed-option');b.append(node('strong',track.name),node('small',creditText(track)+(track.encoded?'':' · Waiting for sound map'),track.encoded?'':'waiting'));list.append(b);}
  if(!data.items.length)list.append(node('small',state.status?.catalog.assets?'No matching songs. Try another title or credit.':'Your songs will appear here after a library scan.'));
}
async function artistSuggestions() {
  const seq=++state.artistSequence;
  const rows=await api('/api/entities?kind=artist&limit=8&q='+encodeURIComponent($('artist-query').value));
  if(seq!==state.artistSequence)return;
  $('artist-results').replaceChildren(...rows.map(row=>button(row.name,()=>{state.artist=row;$('selected-artist').textContent='Context starts from '+row.name;$('artist-query').value=row.name;$('artist-results').replaceChildren();updateSearchState();},'seed-option')));
}
function selectSeed(track) {
  state.seed=track;$('seed-query').value='';$('seed-results').replaceChildren();
  if(track.artist_ids?.length){state.artist={id:track.artist_ids[0],name:track.artists[0]};$('artist-query').value=state.artist.name;$('selected-artist').textContent='Context starts from '+state.artist.name;}
  else{state.artist=null;$('artist-query').value='';$('selected-artist').textContent='Pick an artist or check this song’s performer to use context.';}
  const box=$('selected-seed');box.hidden=false;box.replaceChildren();const heading=node('div',undefined,'seed-title');heading.append(node('strong',track.name),button('×',()=>{state.seed=null;box.hidden=true;updateSearchState();seedSuggestions();},'icon-button'));heading.lastChild.setAttribute('aria-label','Clear starting song');box.append(heading,node('p',creditText(track)),player(track.asset_id));
  if(!track.artist_ids?.length)box.append(button('Check artist',()=>openArtist(track),'text-button')); if(!track.encoded)box.append(button('Prepare this song',async()=>{await startJob('encode',{limit:1,priority_ids:[track.id]});toast('Queued near the front of the sound map. You can keep browsing.');},'secondary seed-prepare'));
  updateSearchState();
}
function updateSearchState() {
  const mode=$('mode').value; $('artist-control').hidden=mode==='audio';$('balance-control').hidden=mode!=='joint';
  $('mode-help').textContent={audio:'Production, texture, rhythm, and other musical qualities.',joint:'Blend the sound with attributed artist and curator connections.',context:'Follow artist similarities, shows, and other source connections.'}[mode];
  let hint='';
  if(mode!=='context'&&!state.seed&&!$('prompt').value.trim())hint='Choose a song, or describe the sound you want.';
  else if(mode!=='context'&&state.seed&&!state.seed.encoded)hint='This song is waiting for the sound map. Prepare it first, or choose a ready song.';
  else if(mode!=='audio'&&!state.artist)hint='Choose a context artist or confirm your starting song’s performer.';
  else if(mode!=='context'&&!(state.status?.active_audio_coverage[$('audio-backend').value]>0))hint='Build this sound map in Library to start searching.';
  $('search-hint').textContent=hint||'Your feedback will shape the next search.';
  $('search-button').disabled=state.searching||Boolean(hint);
}
function request() {const mode=$('mode').value;return {seed_recording_ids:state.seed&&mode!=='context'?[state.seed.id]:[],seed_artist_ids:state.artist&&mode!=='audio'?[state.artist.id]:[],mode,interest:$('interest').value,session_id:sessionId,audio_backend:$('audio-backend').value,context_backend:$('context-backend').value,aggregation:$('aggregation').value,sound_description:state.status.language.configured&&$('use-language').checked?'':$('prompt').value.trim(),sound_weight:mode==='joint'&&$('explicit-balance').checked?Number($('balance').value)/100:null,discovery:Number($('discovery').value)/100,exploration:Number($('exploration').value)/100,suppress_familiar:$('suppress').checked,coverage:$('available-coverage').checked?'available':'complete',limit:10,era_min:$('era-min').value?Number($('era-min').value):null,era_max:$('era-max').value?Number($('era-max').value):null,affect_weight:$('affect-enabled').checked?.25:0,affect_target:$('affect-enabled').checked?{valence:Number($('target-valence').value)/100,energy:Number($('target-energy').value)/100}:null};}
async function saveFeedback(kind,payload,scope,runId,req) {const result=await api('/api/feedback',{kind,payload,scope,run_id:runId,interest:req.interest,session_id:req.session_id});toast('Saved. Your next search will use this. Undo it in Activity.');return result;}
function scopeSelect(req) {const wrap=node('label','Remember this for');const s=node('select');for(const [value,text]of[['session','This session'],['interest','This interest'],['global','All sessions']]){const o=node('option',text);o.value=value;o.disabled=value==='interest'&&req.interest==='all';s.append(o);}wrap.append(s);return[wrap,s];}
function drawItem(item,index,runId,req) {
  const card=node('article',undefined,'card');card.style.animationDelay=(index*25)+'ms';
  const heading=node('div',undefined,'card-heading');heading.append(node('span',String(index+1).padStart(2,'0'),'number'));const title=node('div',undefined,'card-title');title.append(node('h3',item.kind==='artist'?item.name:(item.name||item.entry_track)),node('p',item.kind==='artist'?'Entry track: '+(item.entry_track||'Open artist source'):creditText(item),'artist-line'));heading.append(title);card.append(heading);
  if(item.asset_id){const a=player(item.asset_id);card.append(a);if(item.matched_segments?.candidate_start_seconds!=null)card.append(button('Hear matching passage',async()=>{if(a.readyState===0){a.load();await new Promise((resolve,reject)=>{a.addEventListener('loadedmetadata',resolve,{once:true});a.addEventListener('error',reject,{once:true});});}a.currentTime=item.matched_segments.candidate_start_seconds;await a.play();},'text-button'));}
  const context=node('div',undefined,'context-body');context.hidden=$('blind').checked;const tags=node('div',undefined,'tags');
  if(item.coverage.audio)tags.append(node('span','Sound match','tag'));
  if(item.coverage.context)tags.append(node('span','Context connection','tag'));
  if(item.branches_used.audio&&!item.coverage.audio)tags.append(node('span','Sound unavailable','tag missing'));
  if(item.branches_used.context&&!item.coverage.context)tags.append(node('span','Context unavailable','tag missing'));
  if(item.familiar_at_presentation)tags.append(node('span','Artist you know','tag'));
  else if(item.exposure_count_lower_bound)tags.append(node('span','In your listening history','tag'));
  if(!item.artist_ids.length)tags.append(node('span','Artist unconfirmed','tag missing'));
  context.append(tags);
  const links=node('div',undefined,'source-links');if(item.url)links.append(link(item.url,'Artist / source ↗'));if(item.entry_url)links.append(link(item.entry_url,'Hear entry track ↗'));for(const url of item.source_urls||[])links.append(link(url,'Recording source ↗'));context.append(links);
  if(item.paths.length){const routes=node('details');routes.append(node('summary','Why this connection?'));for(const path of item.paths){const p=node('div',undefined,'path');p.append(node('span',path.map(step=>step.kind.replaceAll('_',' ')).join(' → ')));for(const step of path)p.append(button('Source',async()=>{const ev=await api('/api/evidence/'+step.evidence_id);p.append(details(ev.source,ev.payload));}));routes.append(p);}context.append(routes);}
  card.append(context);
  const heardLabel=node('label',undefined,'check listened-label');const heard=node('input');heard.type='checkbox';heardLabel.append(heard,document.createTextNode('I’ve listened to this recording'));card.append(heardLabel);
  const extra=node('details',undefined,'feedback-detail');extra.append(node('summary','More feedback & details'));const[scopeLabel,scope]=scopeSelect(req);extra.append(scopeLabel);
  const actions=node('div',undefined,'main-actions');const ratingButtons=[];
  for(const[dimension,value,text]of[['sound',1,'Sound works'],['sound',-1,'Sound misses'],['explore',1,'Explore artist']]){const b=button(text,async el=>{await saveFeedback('rating',{entity_id:item.id,dimension,value,listened:true},scope.value,runId,req);el.classList.add('saved');el.textContent='✓ '+text;},value===1?'positive':'');b.disabled=true;ratingButtons.push(b);actions.append(b);}
  if(item.artist_ids.length){actions.append(button('Already know artist',async()=>{await saveFeedback('familiar',{artist_ids:item.artist_ids,familiar:true},'global',runId,req);card.remove();toast('Marked familiar. This artist will be skipped in discovery searches.');}));}
  else if(item.recording_id&&item.asset_id)actions.append(button('Check artist',()=>openArtist({id:item.recording_id,name:item.name,asset_id:item.asset_id,credits:item.source_credits,artists:[]})));
  heard.addEventListener('change',()=>ratingButtons.forEach(b=>b.disabled=!heard.checked));card.append(actions);
  if(item.artist_ids.length)extra.append(button('Like this track',async()=>{if(!heard.checked)throw new Error('Listen first, then tick “I’ve listened”.');await saveFeedback('like',{entity_id:item.id,listened:true},scope.value,runId,req);}));
  extra.append(button('Not interested in this artist',async()=>{if(!heard.checked)throw new Error('Listen first, then tick “I’ve listened”.');await saveFeedback('rating',{entity_id:item.id,dimension:'explore',value:-1,listened:true},scope.value,runId,req);}));
  extra.append(button('Compare with another result',async()=>{if(!heard.checked)throw new Error('Listen first, then tick “I’ve listened”.');if(!state.comparison){state.comparison={item,runId};toast('Choose “Compare” on another result you’ve heard.');return;}if(state.comparison.runId!==runId||state.comparison.item.id===item.id)throw new Error('Choose a different result from this search.');const other=state.comparison.item;state.comparison=null;const choices=node('div',undefined,'actions');for(const[winner,loser]of[[other,item],[item,other]])choices.append(button('Prefer '+winner.name,async()=>{await saveFeedback('pairwise',{winner:winner.id,loser:loser.id,listened:true},scope.value,runId,req);choices.remove();}));extra.append(choices);}));
  if(state.status.language.configured&&!state.status.language.error){const text=node('textarea');text.placeholder='What worked? What missed? Is it just for today?';text.setAttribute('aria-label','Written feedback for '+item.name);extra.append(text,button('Save written feedback',async()=>{const r=await api('/api/language-feedback',{text:text.value,run_id:runId,entity_id:item.id,scope:scope.value,listened:heard.checked});toast(r.interpretation.lesson);text.value='';}));}
  if(item.recording_id){const mood=node('details');mood.append(node('summary','Describe this recording’s mood'));const inputs={};for(const[key,label]of[['valence','Valence: negative → positive'],['energy','Energy: calm → intense']]){const wrap=node('label',label),input=node('input');input.type='range';input.min=-100;input.max=100;input.value=0;wrap.append(input);mood.append(wrap);inputs[key]=input;}mood.append(button('Save mood',async()=>{if(!heard.checked)throw new Error('Listen first, then tick “I’ve listened”.');await saveFeedback('affect',{entity_id:item.recording_id,valence:Number(inputs.valence.value)/100,energy:Number(inputs.energy.value)/100,listened:true},scope.value,runId,req);await refreshStatus();}));extra.append(mood);}
  const promotion=node('details');promotion.append(node('summary','Promotion provenance'));const select=node('select');select.setAttribute('aria-label','Promotion provenance');for(const[value,label]of[['unknown','Unknown'],['reported_paid','I have a report of paid promotion'],['reported_organic','I have a report of organic promotion']]){const o=node('option',label);o.value=value;select.append(o);}promotion.append(select,node('small','Saved as your report; this changes a weighted signal and keeps the artist eligible.'),button('Save report',()=>saveFeedback('promotion',{entity_id:item.id,status:select.value},scope.value,runId,req)));extra.append(promotion);
  extra.append(details('Match measurements',{scores:item.scores,raw:item.raw_scores,coverage:item.coverage,segments:item.matched_segments}));card.append(extra);return card;
}
async function search(event) {
  event?.preventDefault();if(state.searching)return;
  state.searching=true;updateSearchState();message('Finding your next connections…');state.comparison=null;
  const req=request();
  try {const result=await api('/api/search',{request:req,text:state.status.language.configured&&$('use-language').checked?$('prompt').value.trim():'',use_language:$('use-language').checked});state.run=result.run_id;state.items=result.items;state.request=req;$('results').replaceChildren(...result.items.map((item,i)=>drawItem(item,i,result.run_id,req)));$('result-title').textContent=result.items.length+' connections to explore';message(result.warnings.join('\n'));
    if(!result.items.length){const empty=node('div',undefined,'empty-state');empty.append(node('h3','No matches for this combination yet.'),node('p','Try Sound, choose another starting song, or include incomplete maps in Fine-tune.'));$('results').append(empty);}
    $('trace').hidden=false;$('trace-content').textContent=JSON.stringify(result.versions,null,2);
  }catch(e){message(e.message,true);await refreshStatus().catch(()=>{});}finally{state.searching=false;updateSearchState();}
}
async function loadLibrary() {
  const seq=++state.librarySequence;
  const data=await api('/api/library?limit=40&offset='+state.libraryOffset+'&backend='+$('audio-backend').value+'&q='+encodeURIComponent($('library-query').value)+($('library-ready').checked?'&encoded=true':''));
  if(seq!==state.librarySequence)return;state.libraryPage=data;$('library-count').textContent=data.total.toLocaleString()+' recordings';$('library-list').replaceChildren();
  for(const[seq,track]of data.items.entries()){const row=node('article',undefined,'library-track');row.append(node('span',String(state.libraryOffset+seq+1),'track-number'));const info=node('div',undefined,'track-info');info.append(node('strong',track.name),node('p',creditText(track)));row.append(info,node('span',duration(track.duration),'track-meta'));const actions=node('div',undefined,'track-actions');actions.append(button('Play',b=>{let a=info.querySelector('audio');if(!a){a=player(track.asset_id);info.append(a);}if(a.paused){a.play().catch(()=>toast('Use the player controls to start playback.'));b.textContent='Pause';}else{a.pause();b.textContent='Play';}}));actions.append(button(track.encoded?'Explore ↗':'Prepare',async()=>{if(track.encoded){selectSeed(track);showTab('discover');window.scrollTo({top:0,behavior:'smooth'});}else{await startJob('encode',{limit:1,priority_ids:[track.id]});toast('Preparing this song. It will become available when indexing finishes.');}}));actions.append(button('Check artist',()=>openArtist(track)));row.append(actions);$('library-list').append(row);}
  if(!data.items.length)$('library-list').append(node('p',$('library-ready').checked?'No ready songs match this search yet. Uncheck “Ready to explore only” to browse all files.':'No matching songs. Try another search.','field-help'));
  $('library-prev').disabled=state.libraryOffset===0;$('library-next').disabled=!data.has_more;$('library-page').textContent=data.total?`${state.libraryOffset+1}–${state.libraryOffset+data.items.length} of ${data.total.toLocaleString()}`:'0 recordings';
}
function renderProgress() {
  const s=state.status,box=$('library-progress');box.replaceChildren();const main=node('div',undefined,'progress-main');const ready=s.active_audio_coverage.clap||0;
  const running=s.jobs.find(j=>['running','pausing'].includes(j.status));const recent=running||s.jobs[0];
  if(running){const p=running.progress;main.append(node('strong',running.status==='pausing'?'Pausing after this file…':({scan:'Reading your library',model:'Loading the music encoder',encode:'Building your sound map',enrich:'Adding context connections'}[p.stage]||'Getting started…')));main.append(node('p',p.total?`${Number(p.completed||0).toLocaleString()} / ${Number(p.total).toLocaleString()} · Saved work is available now.`:p.message||'Saved work resumes automatically when you restart this task.'));if(p.remaining_seconds){const hours=p.remaining_seconds/3600;main.append(node('p',(hours>=1?'About '+hours.toFixed(1)+' hours remaining.':'About '+Math.ceil(p.remaining_seconds/60)+' minutes remaining.')+' Keep Melos running; you can pause and resume.'));} if(p.total){const bar=node('progress');bar.max=p.total;bar.value=p.completed||0;bar.setAttribute('aria-label','Library task progress');main.append(bar);}}
  else{main.append(node('strong',`${ready.toLocaleString()} songs ready to explore`),node('p',`${s.catalog.assets.toLocaleString()} unique recordings · ${(s.library.failed||0).toLocaleString()} files need attention`));if(recent?.status==='failed')main.append(node('p',recent.error||'The last task stopped. Saved work is safe; try resuming.','error'));}
  if(s.library.failed){main.append(button('See files needing attention',async()=>{const rows=await api('/api/library/problems');main.append(details('Unreadable or missing files',rows));},'text-button'));} box.append(main);const actions=node('div',undefined,'actions');if(running)actions.append(button('Pause',async()=>{await api('/api/jobs/'+running.id+'/pause',{});await refreshStatus();}));else{actions.append(button('Continue sound map',()=>startJob('encode')));if(recent&&['paused','interrupted','failed'].includes(recent.status))actions.append(button('Resume task',async()=>{await api('/api/jobs/'+recent.id+'/resume',{});await refreshStatus();}));}box.append(actions);
}
async function startJob(kind,extra={}) {const result=await api('/api/jobs',{kind,root:$('library-root').value,backend:$('audio-backend').value,...extra});await refreshStatus();return result;}
async function refreshStatus() {
  const previous=state.status;
  state.status=await api('/api/status');const s=state.status;
  $('status').textContent=(s.active_audio_coverage.clap||0).toLocaleString()+' ready · '+s.catalog.assets.toLocaleString()+' songs';
  $('language-state').textContent=s.language.error||(s.language.enabled===false?'Local mode. Describe the sound directly; no language-model calls are made.':s.language.configured?'Language planning is configured.':'Describe the sound directly. Language planning is optional in Library & connections.'); $('language-toggle').hidden=!s.language.configured; if(s.language.error)$('use-language').checked=false;
  $('connection-state').replaceChildren(node('div','Last.fm: '+(s.context.lastfm_configured?'connected':'key needed'),'connection-row'),node('div','Language: '+(s.language.enabled===false?'off · local mode':s.language.error?'needs attention':s.language.configured?s.language.model+' (configured)':'not configured'),'connection-row'),node('div',s.context.verified_performers.toLocaleString()+' checked performer assignments','connection-row'));
  $('enrich-library').disabled=!s.context.lastfm_configured;
  if(!$('library-root').value&&s.library.roots.length)$('library-root').value=s.library.roots[0].path;
  for(const option of $('audio-backend').options)option.textContent=(option.value==='clap'?'Music CLAP':'MuQ-MuLan')+' · '+(s.active_audio_coverage[option.value]||0).toLocaleString()+' ready';
  $('affect-state').textContent=s.affect_labeled_recordings+' recordings labeled. Mood matching needs at least eight labels and a calibration that beats the mean baseline.';$('affect-enabled').disabled=s.affect_labeled_recordings<8;
  renderProgress();updateSearchState();
  if(state.seed&&!state.seed.encoded&&previous?.active_audio_coverage[$('audio-backend').value]!==s.active_audio_coverage[$('audio-backend').value]){const track=await api('/api/library/recordings/'+encodeURIComponent(state.seed.id)+'?backend='+$('audio-backend').value);state.seed=track;if(track.encoded)$('selected-seed').querySelector('.seed-prepare')?.remove();updateSearchState();}
}
function openArtist(track) {state.artistTrack=track;$('artist-song').textContent=track.name;$('artist-credit').textContent=creditText(track);$('performer-name').value=track.artists?.[0]||track.credits?.[0]||track.source_credits?.[0]||'';$('artist-error').textContent='';$('artist-dialog').showModal();$('performer-name').focus();}
async function confirmArtist(event) {event.preventDefault();const b=$('artist-form').querySelector('[type=submit]');b.disabled=true;try{const name=$('performer-name').value.trim(),track=state.artistTrack;const result=await api('/api/library/performer',{recording_ids:[track.id],artist_name:name});track.artists=[name];track.artist_ids=[result.artist_id];if(state.seed?.id===track.id)selectSeed(track);$('artist-dialog').close();toast('Artist confirmed. Context can now use this performer.');await refreshStatus();if(state.tab==='library')await loadLibrary();}catch(e){$('artist-error').textContent=e.message;}finally{b.disabled=false;}}
async function loadHistory(append=false) {const rows=await api('/api/feedback?limit=30&offset='+state.historyOffset),list=$('history-list');if(!append)list.replaceChildren();for(const row of rows){const card=node('article',undefined,'event-row'+(row.active?'':' inactive'));if(row.kind!=='correction')card.append(button(row.active?'Undo':'Restore',async()=>{await api('/api/feedback/'+row.id,{active:!row.active});state.historyOffset=0;await loadHistory();toast('Preference updated. Your next search will use the corrected feedback.');},'undo'));const p=row.payload;card.append(node('strong',({rating:'Listening feedback',like:'Liked track',familiar:'Artist familiarity',pairwise:'Track comparison',lesson:'Preference note',affect:'Mood observation',promotion:'Promotion report',correction:'Correction'}[row.kind]||row.kind)+' · '+({session:'this session',interest:'this interest',global:'all sessions'}[row.scope]||row.scope)),node('small',new Date(row.created_at).toLocaleString()));const text=p.raw_text||p.text||(p.presentation?.name?`${p.presentation.name} · ${p.dimension||row.kind}${p.value!=null?' '+(p.value>0?'positive':p.value<0?'negative':'neutral'):''}`:row.kind==='correction'?(p.active?'Restored an earlier judgment':'Undid an earlier judgment'):'Saved '+row.kind);card.append(node('p',text),details('Details',row));list.append(card);}if(!rows.length&&!append)list.append(node('p','Nothing here yet. Listen to a few connections and tell the search what worked.'));$('history-more').hidden=rows.length<30;}
async function loadReviews(append=false) {const rows=await api('/api/reviews?status='+$('review-filter').value+'&offset='+state.reviewOffset+'&limit=30');const list=$('review-list');if(!append)list.replaceChildren();for(const row of rows){const card=node('article',undefined,'review-card');card.append(node('h3',row.source.name+' → '+row.target.name),node('p',row.reason));const asset=awaitingAsset(row.source);if(asset)card.append(player(asset));card.append(button('Inspect evidence',async()=>card.append(details('Source evidence',await api('/api/evidence/'+row.evidence_id)))));const reason=node('input');reason.placeholder='Reason for this review';reason.setAttribute('aria-label','Reason for reviewing '+row.source.name);card.append(reason);const actions=node('div',undefined,'actions');for(const[status,label]of[['verified','Confirm'],['rejected','Reject'],['proposed','Reopen']])actions.append(button(label,async()=>{await api('/api/reviews/'+row.id,{status,reason:reason.value});state.reviewOffset=0;await loadReviews();await refreshStatus();toast('Review saved. Source connections use the updated identity immediately.');}));card.append(actions);list.append(card);}if(!rows.length&&!append)list.append(node('p','No proposed matches here. Use “Check artist” beside a song to confirm its performer.','field-help'));$('review-more').hidden=rows.length<30;}
function awaitingAsset(source){return source?.namespace==='local_asset'?source.external_key:null;}
$('search-form').addEventListener('submit',search);
$('seed-query').addEventListener('input',debounce(seedSuggestions));$('seed-query').addEventListener('focus',()=>seedSuggestions().catch(e=>toast(e.message,true)));
$('artist-query').addEventListener('input',debounce(artistSuggestions));$('mode').addEventListener('change',()=>{updateSearchState();if($('mode').value!=='audio'&&!state.artist)artistSuggestions().catch(e=>toast(e.message,true));});
$('prompt').addEventListener('input',updateSearchState);
$('audio-backend').addEventListener('change',async()=>{if(state.seed)state.seed.encoded=false;updateSearchState();await seedSuggestions();if(state.seed){const row=await api('/api/library/recordings/'+encodeURIComponent(state.seed.id)+'?backend='+$('audio-backend').value);selectSeed(row);}});
for(const id of ['balance','discovery','exploration'])$(id).addEventListener('input',()=>$(id+'-value').textContent=id==='balance'?`${$(id).value} / ${100-Number($(id).value)}`:$(id).value+'%');
$('blind').addEventListener('change',()=>document.querySelectorAll('.context-body').forEach(e=>e.hidden=$('blind').checked));
$('new-session').addEventListener('click',()=>{sessionId=crypto.randomUUID();try{localStorage.setItem('melos-session',sessionId);}catch{}state.comparison=null;toast('New session. Lasting preferences and familiar artists are remembered.');});
$('browse-library').addEventListener('click',()=>showTab('library'));document.querySelectorAll('nav button').forEach(b=>b.addEventListener('click',()=>showTab(b.dataset.tab)));
$('library-query').addEventListener('input',debounce(async()=>{state.libraryOffset=0;await loadLibrary();}));$('library-ready').addEventListener('change',()=>{state.libraryOffset=0;loadLibrary().catch(e=>toast(e.message,true));});
$('library-prev').addEventListener('click',()=>{state.libraryOffset=Math.max(0,state.libraryOffset-40);loadLibrary().catch(e=>toast(e.message,true));});$('library-next').addEventListener('click',()=>{state.libraryOffset+=40;loadLibrary().catch(e=>toast(e.message,true));});
for(const[id,kind]of[['scan-library','scan'],['index-library','encode'],['enrich-library','enrich']])$(id).addEventListener('click',async()=>{try{await startJob(kind);toast('Started. You can keep browsing while it works.');}catch(e){toast(e.message,true);}});
$('reload-connections').addEventListener('click',async()=>{try{await api('/api/connections/reload',{});await refreshStatus();toast('Connections reloaded from .env.');}catch(e){toast(e.message,true);}});
$('artist-form').addEventListener('submit',confirmArtist);$('close-artist').addEventListener('click',()=>$('artist-dialog').close());
$('review-filter').addEventListener('change',()=>{state.reviewOffset=0;loadReviews().catch(e=>toast(e.message,true));});$('review-more').addEventListener('click',()=>{state.reviewOffset+=30;loadReviews(true).catch(e=>toast(e.message,true));});$('history-more').addEventListener('click',()=>{state.historyOffset+=30;loadHistory(true).catch(e=>toast(e.message,true));});
document.querySelector('.settings details').addEventListener('toggle',event=>{if(event.target.open)loadReviews().catch(e=>toast(e.message,true));});
let polling=false;
async function poll(){if(polling||document.hidden)return;polling=true;try{await refreshStatus();if(state.tab==='library'&&state.status.jobs.some(j=>j.status==='running'))await loadLibrary();}catch(e){$('status').textContent='Connection interrupted';}finally{polling=false;}}
(async()=>{try{await refreshStatus();await seedSuggestions();}catch(e){message(e.message,true);$('status').textContent='Could not open library';}})();
setInterval(poll,8000);
