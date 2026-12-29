const form=document.querySelector('#settings'), notice=document.querySelector('#notice'), runs=document.querySelector('#runs');
async function api(path='', options={}) {
  const r=await fetch('/api/autopilot'+path,options);
  const x=await r.json(); if(!r.ok) throw Error(typeof x.detail==='string'?x.detail:'Requête invalide'); return x;
}
function show(message){notice.textContent=message;}
function button(text,action){const b=document.createElement('button');b.textContent=text;b.onclick=action;return b;}
function render(data){
  runs.replaceChildren();
  for(const r of data.runs){
    const row=document.createElement('div');row.className='run';
    const title=document.createElement('strong');title.textContent=r.kind+' · '+r.state+' · '+r.date;row.append(title);
    const p=document.createElement('p');p.textContent=[r.error,r.report?JSON.stringify(r.report):'',r.post_id?'Postiz : '+r.post_id:''].filter(Boolean).join(' · ');row.append(p);
    if(r.artifact){const a=document.createElement('a');a.textContent='Télécharger la vidéo';a.href='/api/autopilot/'+r.id+'/video';row.append(a);}
    if(['review','failed','uncertain'].includes(r.state))row.append(button('Clôturer après vérification',async()=>{if(!confirm('Vérifiez la vidéo et, en cas de publication incertaine, Postiz. Ce cycle ne sera jamais renvoyé automatiquement. Continuer ?'))return;try{await api('/'+r.id+'/acknowledge',{method:'POST'});await refresh();}catch(e){show(e.message);}}));
    runs.append(row);
  }
  if(!data.runs.length)runs.textContent='Aucun cycle pour le moment.';
}
async function refresh(initial=false){try{const d=await api();if(initial)for(const [k,v] of Object.entries(d.settings)){const el=form.elements[k];if(el)el.type==='checkbox'?el.checked=v:el.value=v;}render(d);}catch(e){show(e.message);}}
form.onsubmit=async e=>{e.preventDefault();const s={};for(const el of form.elements)if(el.name)s[el.name]=el.type==='checkbox'?el.checked:el.type==='number'?Number(el.value):el.value;
try{await api('',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(s)});show('Configuration enregistrée.');await refresh();}catch(e){show(e.message);}};
document.querySelector('#preview').onclick=async()=>{try{await api('/preview',{method:'POST'});show('Test local réservé : aucune publication.');await refresh();}catch(e){show(e.message);}};
document.querySelector('#load').onclick=async()=>{try{const items=await api('/channels');const list=document.querySelector('#channels');list.replaceChildren();for(const x of items){const o=document.createElement('option');o.value=x.id;o.label=x.name;list.append(o);}show(items.length+' chaîne(s) trouvée(s).');}catch(e){show(e.message);}};
refresh(true);setInterval(refresh,5000);
