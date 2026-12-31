const $=s=>document.querySelector(s), form=$('#settings'), notice=$('#notice'), runs=$('#runs'), selector=$('#campaign');
let selected='default', dirty=false, busy=false, frame=0;
const statuses={queued:'En file',generating:'Scénario',rendering:'Rendu',validating:'Validation',uploading:'Transfert',publishing:'Programmation',validated:'Validée',scheduled:'Programmée',published:'Publiée · confirmée',draft:'Brouillon',review:'À vérifier',failed:'Échec',uncertain:'Envoi incertain',dismissed:'Incident clôturé'};
const kinds={long:'Vidéo classique',short:'Short',derived:'Short extrait'};
const number=n=>n===null||n===undefined?'—':Number(n).toLocaleString('fr-FR');
function node(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;}
function show(message,focus=false){notice.hidden=false;notice.textContent=message;if(focus)notice.scrollIntoView({block:'center',behavior:'smooth'});}
async function api(path='', options={}, useCampaign=true){
 const url='/api/autopilot'+path+(useCampaign?(path.includes('?')?'&':'?')+'campaign='+encodeURIComponent(selected):'');
 const r=await fetch(url,options);const x=await r.json();if(!r.ok)throw Error(typeof x.detail==='string'?x.detail:'Requête invalide');return x;
}
function fields(s){for(const [k,v] of Object.entries(s)){const el=form.elements[k];if(!el)continue;if(el instanceof RadioNodeList)el.value=v;else if(el.type==='checkbox')el.checked=v;else el.value=v;}dirty=false;updateFields();}
function updateFields(){
 const f=form.elements.format.value;
 $('#long-field').hidden=f==='short';$('#short-field').hidden=f==='long';
 form.elements.topic.required=form.elements.source_mode.value==='mixed';
 const quota=f==='quota';
 $('#frequency-field').hidden=quota;$('#long-frequency-field').hidden=!quota;$('#short-frequency-field').hidden=!quota;
 $('#estimate').textContent=number((quota?Number(form.elements.long_frequency.value)+Number(form.elements.short_frequency.value):Number(form.elements.frequency.value))*7);
}
function link(text,url){const a=node('a',text,'button');a.href=url;return a;}
function render(d){
 const current=selected;
 selector.replaceChildren();for(const c of d.campaigns){const o=node('option',c.settings.name+(c.settings.enabled?' · active':''));o.value=c.id;selector.append(o);}selector.value=current;
 $('#campaign-state').textContent=d.settings.enabled?'Cycles actifs':'En pause';$('#campaign-state').className='pill '+(d.settings.enabled?'good':'');
 const chosen=d.postiz_instances.find(x=>x.id===form.elements.postiz_instance.value);
 $('#postiz-status').textContent=(chosen?.label||'Postiz')+(chosen?.configured?' · clé configurée':' · clé à configurer');$('#postiz-status').className='pill '+(chosen?.configured?'good':'warn');
 try{const u=new URL(chosen?.public_url||d.postiz_url);if(['http:','https:'].includes(u.protocol))$('#postiz-link').href=u.href;}catch{}
 $('#daily').textContent=number(d.settings.format==='quota'?d.settings.long_frequency+d.settings.short_frequency:d.settings.frequency);$('#validated').textContent=d.runs.filter(r=>r.report).length;$('#scheduled').textContent=d.runs.filter(r=>r.state==='scheduled'||r.state==='draft').length;
 $('#views').textContent=number(d.insights.views);$('#views-detail').textContent=d.insights.observed+' vidéo(s) mesurée(s)';
 const stats=d.insights.formats,chart=$('#chart');chart.replaceChildren();const max=Math.max(1,...Object.values(stats).map(x=>x.views_per_day||0));
 for(const [k,s] of Object.entries(stats)){const row=node('div',undefined,'bar-row');row.append(node('span',k==='long'?'Classique':'Shorts'));const track=node('div',undefined,'track'),fill=node('span');fill.style.width=((s.views_per_day||0)/max*100)+'%';track.append(fill);row.append(track,node('span',number(s.views_per_day)));chart.append(row);}
 $('#recommendation').textContent=d.insights.recommendation?'Format recommandé : '+kinds[d.insights.recommendation]+'. Échantillon 2–14 jours, comparaison indicative.':'Pas encore assez de données comparables pour privilégier un format.';
 const plan=$('#week-plan');plan.replaceChildren();
 const fmt=new Intl.DateTimeFormat('fr-FR',{timeZone:d.settings.timezone,weekday:'long',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'});
 for(const p of d.plan||[]){const row=node('div',undefined,'run no-image');row.append(node('strong',fmt.format(new Date(p.date))),node('p',(p.kind?kinds[p.kind]+' · ':'')+(p.title?p.title+' · ':'')+(statuses[p.state]||({pending:'À préparer',past:'Passé',protected:'Créneau protégé (ancien calendrier)'}[p.state])||p.state)+(p.publication_date?' · Envoi prévu '+fmt.format(new Date(p.publication_date)):'')));plan.append(row);}
 const list=$('#story-list');list.replaceChildren();
 for(const story of d.stories||[]){const row=node('div',undefined,'run no-image');row.append(node('strong',story.subject),node('p',story.words+' mots · '+(statuses[story.state]||'En attente')));
 if(!story.run_id){const b=node('button','Retirer');b.type='button';b.onclick=async()=>{if(!confirm('Retirer cette histoire en attente ?'))return;try{await api('/stories/'+story.id,{method:'DELETE'});await refresh();}catch(e){show(e.message,true);}};row.append(b);}list.append(row);}
 if(!list.children.length)list.append(node('p','Aucune histoire dans la file.','muted'));
 runs.replaceChildren();for(const r of d.runs){
   const row=node('article',undefined,'run'+(r.thumbnail?'':' no-image'));
   if(r.thumbnail){const img=node('img');img.src='/api/autopilot/'+r.id+'/thumbnail';img.alt='Miniature générée';img.loading='lazy';row.append(img);}
   const info=node('div'), head=node('div',undefined,'run-head');
   head.append(node('strong',r.seo?.title||kinds[r.kind]||r.kind),node('span',(r.quarantined?'Incident isolé':r.publication_proof?'Publiée · confirmée':r.state==='review'&&r.resume_after?'Reprise automatique prévue':statuses[r.state]||r.state),'pill '+(['review','failed','uncertain'].includes(r.state)?'warn':['validated','scheduled','draft'].includes(r.state)?'good':'')));
   info.append(head,node('p',new Date(r.date).toLocaleString('fr-FR')+' · '+(kinds[r.kind]||r.kind)+(r.preview?' · Test local':'')+(r.delivery_job?' · Transfert manuel':'')));
   if(r.error)info.append(node('p',r.error));
   if(r.quarantined)info.append(node('p','Créneau conservé, aucune publication. Les prochains créneaux peuvent continuer. '+(r.quarantine_reason||'')));
   if(r.state==='review'&&r.resume_after)info.append(node('p','Prochaine tentative à partir de '+new Date(r.resume_after*1000).toLocaleString('fr-FR')+' · '+(r.auto_resumes||0)+'/'+(r.auto_resume_limit||3)+' reprises utilisées'+((r.preview||r.resume_local_only)?' · local uniquement':' · chaîne active et paramètres inchangés requis')));
   if(r.state==='review'&&r.recovery_exhausted)info.append(node('p','Budget de reprises automatiques épuisé. Vérification requise ; aucune publication.'));
   if(r.script_progress){const p=r.script_progress;const stage={writing:'Rédaction',duration_rewrite:'Ajustement de durée',review:'Validation éditoriale',complete:'Manuscrit terminé'}[p.stage]||p.stage;info.append(node('p',stage+' : '+p.part+'/'+p.total+(p.attempt?' · tentative '+p.attempt:'')+(p.code?' · '+p.code:'')+(p.words!==undefined?' · '+p.words+' mots / cible '+p.word_target:'')+(p.scenes!==undefined?' · '+p.scenes+' scènes':'')+(p.max_words!==undefined?' · limites '+p.min_words+'–'+p.max_words+' mots, '+p.max_scenes+' scènes, 3450 caractères':'')+(p.characters!==undefined?' · '+p.characters+' caractères':'')));}
   if(r.duration_report){const d=r.duration_report;info.append(node('p','Narration : '+d.raw_seconds+' s → '+d.planned_seconds+' s · cible '+d.target_seconds+' s · tempo ×'+d.tempo+(d.status==='rejected'?' · hors tolérance':'')+(r.duration_revisions?' · réécriture '+r.duration_revisions+'/2':'')));}
   if(r.annotation_report){const a=r.annotation_report;const detail=node('details');detail.append(node('summary','Annotations Workspace : '+a.validated+'/'+a.total+' · '+a.requests+' requête(s)'));for(const x of a.reasons||[])detail.append(node('p',x.count+' × '+x.label+' ('+x.code+')'));if(a.reasons?.length)detail.open=true;info.append(detail);}
   if(r.state==='generating'&&r.annotation_progress?.total)info.append(node('p','Annotations : '+r.annotation_progress.done+'/'+r.annotation_progress.total+' scènes traitées.'));
   if(r.report)info.append(node('p',Math.round(r.report.duration)+' s · '+r.report.width+'×'+r.report.height+' · '+r.report.lufs+' LUFS'));
   if(r.metrics)info.append(node('p',number(r.metrics.views)+' vues · '+number(r.metrics.likes)+' likes · '+number(r.metrics.comments)+' commentaires'));
   if(r.post_id)info.append(node('p','Postiz : '+r.post_id));
   if(r.publication_proof)info.append(node('p','YouTube : publication vérifiée'));
   if(r.local_media_removed)info.append(node('p','Vidéos locales supprimées · '+number(Math.round((r.cleanup_bytes||0)/1048576))+' Mio libérés'));
   if(r.cleanup_status==='api_key_required')info.append(node('p','Nettoyage en attente : clé YouTube Data API requise.'));
   if(r.cleanup_status==='legacy_preserved')info.append(node('p','Ancien rendu conservé : empreinte avant transfert indisponible.'));
   if(r.seo&&r.seo.source!=='workspace')info.append(node('p','SEO Workspace non validé ou ancien : aperçu local uniquement, publication bloquée.'));
   if(r.seo){const details=node('details');details.append(node('summary','Titre, description et mots-clés'),node('p',r.seo.description),node('p',(r.seo.tags||[]).join(' · ')));info.append(details);}
   const actions=node('div',undefined,'actions');if(r.project)actions.append(link('Ouvrir le projet','/?project='+encodeURIComponent(r.project)));if(r.publication_proof?.video_id&&/^[A-Za-z0-9_-]{11}$/.test(r.publication_proof.video_id))actions.append(link('Voir sur YouTube','https://www.youtube.com/watch?v='+r.publication_proof.video_id));if(r.artifact&&!r.local_media_removed)actions.append(link('Vidéo','/api/autopilot/'+r.id+'/video'));if(r.thumbnail)actions.append(link('Miniature','/api/autopilot/'+r.id+'/thumbnail'));
   if(['review','failed','dismissed'].includes(r.state)&&r.project&&!r.artifact&&!r.post_id&&r.annotation_report?.provider==='workspace'&&r.annotation_report.validated<=r.annotation_report.total){
     const complete=r.annotation_report.validated===r.annotation_report.total;const b=node('button',complete?'Reprendre la production':'Reprendre les annotations IA');b.type='button';
     b.onclick=async()=>{if(dirty){show('Enregistrez d’abord les modifications.',true);return;}if(!confirm(complete?'Reprendre le rendu local, avec réécriture du manuscrit si sa durée est incorrecte ? Aucun envoi à Postiz.':'Reprendre les annotations manquantes et rendre la vidéo localement ? Aucun envoi à Postiz.'))return;b.disabled=true;try{await api('/'+r.id+'/resume',{method:'POST'});show('Reprise réservée : les essais précédents restent conservés.',true);await refresh();}catch(e){show(e.message,true);b.disabled=false;}};actions.append(b);
   }
   if(((r.state==='validated'&&!r.delivery_job)||(r.state==='review'&&r.delivery_retryable))&&r.report&&r.seo&&r.seo.source==='workspace'&&r.artifact&&r.thumbnail&&!r.post_id&&r.annotation_report?.total>0&&r.annotation_report.validated===r.annotation_report.total){
     const b=node('button',r.delivery_retryable?'Réessayer le brouillon':'Envoyer en brouillon Postiz');b.type='button';
     b.onclick=async()=>{if(dirty){show('Enregistrez d’abord les modifications.',true);return;}if(d.settings.enabled||d.settings.publication!=='draft'||d.settings.visibility!=='private'||!d.settings.channel||!d.settings.approved||!d.postiz_configured){show('Mettez la chaîne en pause, choisissez Brouillons Postiz et Privée, sélectionnez la chaîne YouTube, autorisez les envois et enregistrez.',true);return;}if(!confirm('Créer un brouillon privé dans Postiz à partir de cette vidéo vérifiée ? Aucune publication YouTube automatique.'))return;b.disabled=true;try{await api('/'+r.id+'/draft',{method:'POST'});show('Transfert du brouillon réservé.',true);await refresh();}catch(e){show(e.message,true);b.disabled=false;}};actions.append(b);
   }
   if(['review','failed','uncertain'].includes(r.state)){const b=node('button','Clôturer après vérification');b.type='button';b.onclick=async()=>{if(!confirm('Vérifier Postiz et la vidéo avant de clôturer. Aucun renvoi automatique.'))return;try{await api('/'+r.id+'/acknowledge',{method:'POST'});await refresh();}catch(e){show(e.message,true);}};actions.append(b);}
   info.append(actions);row.append(info);runs.append(row);
 }
 if(!d.runs.length)runs.append(node('p','Aucun cycle pour cette chaîne. Enregistrez ses préférences puis lancez un test local.','muted'));
}
async function refresh(initial=false){const seq=++frame;try{const d=await api();if(seq!==frame)return;if(initial&&!dirty)fields(d.settings);render(d);}catch(e){show(e.message);}}
form.addEventListener('input',e=>{dirty=true;if(e.target.name==='postiz_instance'){form.elements.channel.value='';form.elements.approved.checked=false;form.elements.enabled.checked=false;$('#channels').replaceChildren();}updateFields();});
form.onsubmit=async e=>{e.preventDefault();if(busy)return;busy=true;const s={};for(const el of form.elements)if(el.name&&el.type!=='radio')s[el.name]=el.type==='checkbox'?el.checked:(el.type==='number'||el.name==='lookahead_days')?Number(el.value):el.value;s.format=form.elements.format.value;s.style=form.elements.style.value;
 try{await api('',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(s)});dirty=false;show('Configuration enregistrée.');await refresh(true);}catch(e){show(e.message);}finally{busy=false;}};
selector.onchange=()=>{if(dirty&&!confirm('Abandonner les modifications non enregistrées ?')){selector.value=selected;return;}selected=selector.value;$('#channels').replaceChildren();dirty=false;refresh(true);};
$('#new').onclick=async()=>{if(dirty&&!confirm('Abandonner les modifications non enregistrées ?'))return;const name=prompt('Nom de la nouvelle chaîne');if(!name?.trim())return;try{const c=await api('/campaigns',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:name.trim()})},false);selected=c.id;dirty=false;await refresh(true);}catch(e){show(e.message);}};
$('#preview').onclick=async()=>{if(dirty){show('Enregistrez d’abord les modifications.',true);return;}try{await api('/preview',{method:'POST'});show('Test local réservé : aucune publication.',true);await refresh();}catch(e){show(e.message,true);}};
$('#load').onclick=async()=>{try{const instance=form.elements.postiz_instance.value, campaign=selected;const items=await api('/channels?instance='+encodeURIComponent(instance));if(selected!==campaign||form.elements.postiz_instance.value!==instance)return;const list=$('#channels');list.replaceChildren();for(const x of items){const o=node('option');o.value=x.id;o.label=x.name;list.append(o);}show(items.length+' chaîne(s) trouvée(s). Sélectionnez un identifiant.');}catch(e){show(e.message);}};
$('#trends').onclick=async()=>{const list=$('#trendlist');list.textContent='Chargement…';try{const d=await api('/trends?region='+encodeURIComponent($('#region').value));list.replaceChildren();if(!d.configured){list.textContent='Configurer YOUTUBE_DATA_API_KEY dans .env pour consulter les tendances.';return;}for(const x of d.items){const n=node('div',undefined,'trend');n.append(node('strong',x.title),node('small',x.channel+' · '+number(x.views)+' vues'));list.append(n);}if(!d.items.length)list.textContent='Aucun résultat disponible.';}catch(e){list.textContent=e.message;}};
$('#story-form').onsubmit=async e=>{e.preventDefault();const f=e.currentTarget;const campaign=selected;const payload={subject:f.elements.subject.value,text:f.elements.text.value};const b=f.querySelector('button');b.disabled=true;try{await api('/stories',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});if(selected===campaign)f.reset();show('Histoire ajoutée. Elle sera réservée au prochain créneau disponible.',true);await refresh();}catch(e){show(e.message,true);}finally{b.disabled=false;}};
refresh(true);setInterval(()=>{if(!busy)refresh();},5000);

