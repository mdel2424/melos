const $ = id => document.getElementById(id);
let currentRun = null, currentItems = [], status = null, seeds = null, comparison = null;
let sessionId = localStorage.getItem('melos-session') || crypto.randomUUID();
localStorage.setItem('melos-session', sessionId);

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}
async function api(path, body, method = 'POST') {
  const response = await fetch(path, body === undefined ? {} : {method, headers: {'Content-Type':'application/json'}, body: JSON.stringify(body)});
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Check the entered values.');
  return data;
}
function link(url, label) {
  const a = node('a', label);
  try { const parsed = new URL(url); if (!['http:', 'https:'].includes(parsed.protocol)) return a; a.href = parsed.href; }
  catch { return a; }
  a.target = '_blank'; a.rel = 'noreferrer noopener'; return a;
}
function message(text, error = false) { $('notice').textContent = text; $('notice').className = error ? 'error' : ''; }
function button(text, fn, className) {
  const b = node('button', text, className); b.type = 'button';
  b.addEventListener('click', async () => { b.disabled = true; try { await fn(); } catch (e) { message(e.message, true); } finally { b.disabled = false; } }); return b;
}
function details(label, content) {
  const d = node('details'); d.append(node('summary', label));
  const pre = node('pre', JSON.stringify(content, null, 2)); d.append(pre); return d;
}
function audio(assetId) { const a = node('audio'); a.controls = true; a.preload = 'none'; a.src = '/api/audio/' + encodeURIComponent(assetId); return a; }
function request() {
  const mode = $('mode').value;
  return {seed_artist_ids: $('artist').value && mode !== 'audio' ? [$('artist').value] : [],
    seed_recording_ids: $('recording').value && mode !== 'context' ? [$('recording').value] : [],
    interest: $('interest').value, session_id: sessionId, mode,
    audio_backend: $('audio-backend').value, context_backend: $('context-backend').value,
    aggregation: $('aggregation').value, sound_description: $('sound-description').value,
    sound_weight: $('explicit-balance').checked ? Number($('balance').value)/100 : null,
    discovery: Number($('discovery').value)/100, exploration: Number($('exploration').value)/100,
    suppress_familiar: $('suppress').checked, coverage: 'complete', limit: 10,
    affect_weight: $('affect-enabled').checked ? .25 : 0,
    affect_target: $('affect-enabled').checked ? {valence:Number($('target-valence').value)/100,energy:Number($('target-energy').value)/100} : null};
}
function scopeSelect() {
  const label = node('label', 'Save feedback for'); const s = node('select');
  for (const [value, text] of [['session','This session'],['interest','This interest'],['global','All sessions']]) {
    const option = node('option', text); option.value = value; if (value === 'interest' && $('interest').value === 'all') option.disabled = true; s.append(option);
  }
  label.append(s); return [label, s];
}
async function feedback(kind, payload, scope) {
  const result = await api('/api/feedback', {kind, payload, run_id:currentRun, scope, interest:$('interest').value, session_id:sessionId});
  message('Saved. Your next search will use this feedback. You can undo it in Feedback history.'); return result;
}
function drawItem(item, index) {
  const card = node('article', undefined, 'card');
  const heading = node('div', undefined, 'card-heading'); heading.append(node('div', String(index+1).padStart(2,'0'), 'number'));
  const title = node('div'); title.append(node('h3', item.name), node('p', item.artists.length ? item.artists.join(' · ') : 'Performer awaiting review', 'artist-line')); heading.append(title); card.append(heading);
  if (item.asset_id) {
    const player=audio(item.asset_id); card.append(player);
    if(item.matched_segments?.candidate_start_seconds !== null && item.matched_segments?.candidate_start_seconds !== undefined) card.append(button('Hear matched passage',async()=>{player.currentTime=item.matched_segments.candidate_start_seconds;await player.play();}));
  }
  else if (item.entry_track) card.append(node('p', 'Entry track: ' + item.entry_track));
  const context = node('div', undefined, 'context-body'); context.hidden = $('blind').checked;
  const tags = node('div', undefined, 'tags');
  for (const [branch, covered] of Object.entries(item.coverage)) {
    const unused=item.branches_used?.[branch]===false;
    tags.append(node('span', `${branch}: ${unused ? 'not used' : covered ? 'available' : 'unresolved'}`, unused||covered ? 'tag' : 'tag missing'));
  }
  tags.append(node('span', item.familiar_at_presentation ? 'Confirmed familiar' : item.exposure_count_lower_bound ? 'Prior listening exposure' : 'Familiarity unconfirmed', 'tag'));
  context.append(tags);
  context.append(node('div', `Sound ${item.scores.sound?.toFixed(3) ?? '—'} · Context ${item.scores.context?.toFixed(3) ?? '—'} · Joint ${item.joint_score.toFixed(3)}`, 'scores'));
  if (item.url) context.append(link(item.url, 'Open source ↗'));
  if (item.entry_url) { const entry=node('div');entry.append(link(item.entry_url,'Find this entry track ↗'));context.append(entry); }
  for(const url of item.source_urls||[]){const reference=node('div');reference.append(link(url,'Recording source reference ↗'));context.append(reference);}
  if (item.paths.length) {
    const paths = node('details'); paths.append(node('summary', 'Inspect discovery routes'));
    for (const path of item.paths) {
      const p = node('div', undefined, 'path'); p.append(node('span', path.map(step => step.kind.replaceAll('_',' ')).join(' → ') + ' '));
      for (const step of path) p.append(button('Evidence', async () => { const ev = await api('/api/evidence/' + step.evidence_id); p.append(details(ev.source + ' · ' + ev.locator, ev.payload)); }));
      paths.append(p);
    }
    context.append(paths);
  } else if (item.scores.context !== null) context.append(node('small','Learned embedding match; no bounded source path captured for this result.'));
  card.append(context);
  const fields = node('div', undefined, 'feedback-fields');
  const listenedLabel = node('label', undefined, 'check'); const listened = node('input'); listened.type='checkbox'; listenedLabel.append(listened, document.createTextNode('I listened to this recording')); fields.append(listenedLabel);
  const [scopeLabel, scope] = scopeSelect(); fields.append(scopeLabel);
  const actions = node('div', undefined, 'actions');
  for (const [dimension, value, text] of [['sound',1,'Sound works'],['sound',-1,'Sound misses'],['explore',1,'Explore artist'],['explore',-1,'Not interested']]) {
    actions.append(button(text, async () => { if (!listened.checked) throw new Error('Listen first, then mark “I listened”.'); await feedback('rating', {entity_id:item.id, dimension, value, listened:true},scope.value); }, value === 1 ? 'positive' : ''));
  }
  if (item.artist_ids.length) {
    actions.append(button('Already familiar', async () => { await feedback('familiar',{artist_ids:item.artist_ids,familiar:true},'global'); card.remove(); }));
    actions.append(button('Like track', async () => { if (!listened.checked) throw new Error('Listen first, then mark “I listened”.'); await feedback('like',{entity_id:item.id,listened:true},scope.value); }));
  }
  actions.append(button('Compare', async () => {
    if (!listened.checked) throw new Error('Listen first, then mark “I listened”.');
    if (!comparison) { comparison = item; message(`Now choose Compare on another heard recording to compare with “${item.name}”.`); return; }
    if (comparison.id === item.id) throw new Error('Choose another recording.');
    const first = comparison; comparison = null;
    const choices = node('div', undefined, 'actions');
    for (const [winner,loser] of [[first,item],[item,first]]) choices.append(button('Prefer ' + winner.name, async () => { await feedback('pairwise',{winner:winner.id,loser:loser.id,listened:true},scope.value); choices.remove(); }));
    fields.append(choices); message('Choose which of the two heard recordings you prefer.');
  })); fields.append(actions);
  const mood = node('details'); mood.append(node('summary', 'Calibrate this recording’s mood'));
  const moodInputs = {};
  for (const [key,text] of [['valence','Valence: negative → positive'],['energy','Energy: calm → intense']]) {
    const label = node('label',text); const input=node('input'); input.type='range'; input.min=-100; input.max=100; input.value=0; label.append(input); mood.append(label); moodInputs[key]=input;
  }
  mood.append(button('Save mood observation',async()=>{if(!listened.checked)throw new Error('Listen first, then mark “I listened”.');await feedback('affect',{entity_id:item.recording_id||item.id,valence:Number(moodInputs.valence.value)/100,energy:Number(moodInputs.energy.value)/100,listened:true},scope.value);}));
  if(item.recording_id)fields.append(mood);
  const promotion=node('details');promotion.append(node('summary','Promotion provenance'));
  const sourceStatus=node('select');
  for(const [value,text] of [['unknown','Unknown'],['reported_paid','I have a report of paid promotion'],['reported_organic','I have a report of organic promotion']]){const option=node('option',text);option.value=value;sourceStatus.append(option);}
  promotion.append(sourceStatus,node('small','Saved as your report. This changes a weighted signal and keeps the artist eligible.'),button('Save provenance report',()=>feedback('promotion',{entity_id:item.id,status:sourceStatus.value},scope.value)));fields.append(promotion);
  if (status.language.configured) {
    const text = node('textarea'); text.placeholder='What worked, what missed, and is it just for today?'; fields.append(text);
    fields.append(button('Save language feedback', async () => { const result = await api('/api/language-feedback',{text:text.value,run_id:currentRun,entity_id:item.id,scope:scope.value,listened:listened.checked}); fields.append(node('p',result.interpretation.lesson,'success')); message('Saved the raw feedback and scoped interpretation.'); }));
  }
  card.append(fields); return card;
}
async function search(event) {
  event?.preventDefault(); $('search-button').disabled=true; message('Searching the catalog…'); comparison=null;
  try {
    const result = await api('/api/search',{request:request(),text:$('language').value});
    currentRun=result.run_id; currentItems=result.items; $('results').replaceChildren(...result.items.map(drawItem));
    $('result-title').textContent=`${result.items.length} connections to hear`;
    message(result.warnings.join('\n') || 'Listen before judging. Scores describe this search; familiarity remains unconfirmed until you tell us.');
    $('trace').hidden=false; $('trace-content').textContent=JSON.stringify(result.versions,null,2);
  } catch (e) { message(e.message,true); } finally { $('search-button').disabled=false; }
}
async function showReviews() {
  const rows = await api('/api/reviews?status='+$('review-filter').value); const list=$('review-list'); list.replaceChildren();
  rows.sort((a,b)=>Number(b.role==='performer')-Number(a.role==='performer')||a.source.name.localeCompare(b.source.name));
  for (const row of rows) {
    const card=node('article',undefined,'panel review-card'); card.append(node('h2',`${row.source.name} → ${row.target.name}`));
    card.append(node('div',`${row.role} · ${row.source.namespace} → ${row.target.namespace}`,'review-source'),node('p',row.reason));
    if (row.role==='performer') { const asset=seeds.recordings.find(r=>r.id===row.source_id); if(asset) card.append(audio(asset.asset_id)); }
    card.append(button('Inspect evidence', async()=>{card.append(details('Source evidence',await api('/api/evidence/'+row.evidence_id)));}));
    const reason=node('input'); reason.placeholder='Reason for your review'; card.append(reason);
    const actions=node('div',undefined,'actions');
    for(const [value,label] of [['verified','Verify'],['rejected','Reject'],['proposed','Reopen']]) actions.append(button(label,async()=>{await api('/api/reviews/'+row.id,{status:value,reason:reason.value});await showReviews();message('Identity review saved. Retrain the learned context model after changing graph joins.');}));
    card.append(actions); list.append(card);
  }
  if(!rows.length) list.append(node('p','No items in this queue.'));
}
async function showHistory() {
  const rows=await api('/api/feedback'); const list=$('history-list');list.replaceChildren();
  for(const row of rows) {
    const card=node('article',undefined,'event-row'+(row.active?'':' inactive'));
    if(row.kind!=='correction') card.append(button(row.active?'Undo':'Restore',async()=>{await api('/api/feedback/'+row.id,{active:!row.active});await showHistory();}));
    card.append(node('strong',row.kind+' · '+row.scope),node('small',row.created_at),node('p',row.payload.text||row.payload.raw_text||JSON.stringify(row.payload.delta||{dimension:row.payload.dimension,value:row.payload.value,artist_ids:row.payload.artist_ids,active:row.payload.active})),details('Inspect event',row));list.append(card);
  }
  if(!rows.length) list.append(node('p','No feedback yet. Your first real judgments start the adaptive loop.'));
}
async function init() {
  [status,seeds]=await Promise.all([api('/api/status'),api('/api/seeds')]);
  $('status').textContent=`${status.catalog.assets} recordings · ${status.catalog.relations.toLocaleString()} relationships`;
  for(const row of seeds.artists.sort((a,b)=>a.name.localeCompare(b.name))){const option=node('option',row.name);option.value=row.id;$('artist').append(option);}
  for(const row of seeds.recordings.sort((a,b)=>a.name.localeCompare(b.name))){const option=node('option',row.name);option.value=row.id;$('recording').append(option);}
  $('artist').value=seeds.artists.find(a=>a.name==='fakemink')?.id||'';
  $('session-state').textContent='Session '+sessionId.slice(0,8);
  $('language').disabled=!status.language.configured;
  $('language-state').textContent=status.language.configured ? `OpenRouter · ${status.language.model}` : 'Set OPENROUTER_API_KEY and OPENROUTER_MODEL in .env to enable this.';
  $('affect-state').textContent=`${status.affect_labeled_recordings} recordings labeled. Matching requires at least eight and a calibration that beats the mean baseline.`;
  $('affect-enabled').disabled=status.affect_labeled_recordings<8;
}
$('search-form').addEventListener('submit',search);
$('recording').addEventListener('change',()=>{const row=seeds.recordings.find(r=>r.id===$('recording').value);$('seed-audio').hidden=!row;if(row)$('seed-audio').src='/api/audio/'+row.asset_id;});
$('new-session').addEventListener('click',()=>{sessionId=crypto.randomUUID();localStorage.setItem('melos-session',sessionId);$('session-state').textContent='Session '+sessionId.slice(0,8);message('New session. Enduring preferences and confirmed familiarity remain available.');});
$('blind').addEventListener('change',()=>document.querySelectorAll('.context-body').forEach(e=>e.hidden=$('blind').checked));
for(const id of ['balance','discovery','exploration'])$(id).addEventListener('input',()=>$(id+'-value').textContent=$(id).value+'%');
document.querySelectorAll('nav button').forEach(b=>b.addEventListener('click',async()=>{document.querySelectorAll('.tab').forEach(s=>s.hidden=s.id!==b.dataset.tab);document.querySelectorAll('nav button').forEach(x=>x.classList.toggle('selected',x===b));try{if(b.dataset.tab==='reviews')await showReviews();if(b.dataset.tab==='history')await showHistory();}catch(e){message(e.message,true);}}));
$('review-filter').addEventListener('change',()=>showReviews().catch(e=>message(e.message,true)));
init().catch(e=>message(e.message,true));
