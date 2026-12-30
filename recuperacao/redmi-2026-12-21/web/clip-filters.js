(function (root, factory) {
 const helpers=factory();
 if(typeof module==='object'&&module.exports)module.exports=helpers;
 else root.CortaLiveClipFilters=helpers.create();
})(typeof window==='object'?window:globalThis, function () {
 'use strict';
 const clean=text=>String(text??'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLocaleLowerCase('pt-BR').replace(/\s+/g,' ').trim();
 const streamer=clip=>String(clip?.source_name??'').trim();
 function day(clip){
   for(const raw of [clip?.source_date,clip?.created]){
     const seconds=Number(raw);
     if(!Number.isFinite(seconds)||seconds<=0)continue;
     const date=new Date(seconds*1000);
     if(!Number.isFinite(date.getTime()))continue;
     return [date.getFullYear(),String(date.getMonth()+1).padStart(2,'0'),String(date.getDate()).padStart(2,'0')].join('-');
   }
   return '';
 }
 function statusOf(clip){
   const readyEdit=clip?.reedited===true||clip?.reedited===1||Number(clip?.edit_count)>0;
   const publicPost=clip?.published===true||clip?.published===1||clip?.publication_state==='PUBLISHED';
   return {ready:!readyEdit&&!publicPost,reedited:readyEdit,published:publicPost};
 }
 function scoreValue(clip){
   const n=clip?.editorial_state?clip.editorial_score:clip?.score;
   return typeof n==='number'&&Number.isFinite(n)&&n>0&&n<=100?n:null;
 }
 function scoreLabel(clip){
   const n=scoreValue(clip);
   return n===null?(clip?.editorial_state?'Avaliação pendente':'Sem nota'):(clip?.editorial_state?'Qualidade ':'Atividade ')+n.toLocaleString('pt-BR',{maximumFractionDigits:1})+'/100';
 }
 function apply(clips, criteria={}){
   const q=clean(criteria.query), tokens=q?q.split(' '):[];
   const {channel,from,to,status}=criteria;
   const matches=clips.filter(clip=>{
     if(channel&&clean(streamer(clip))!==channel)return false;
     if(status&&!statusOf(clip)[status])return false;
     if(from||to){
       const when=day(clip);
       if(!when||(from&&when<from)||(to&&when>to))return false;
     }
     if(tokens.length){
       const text=clean([clip.series_title,clip.suggested_title,clip.title].filter(Boolean).join(' '));
       if(!tokens.every(token=>text.includes(token)))return false;
     }
     return true;
   });
   if(criteria.sort==='score')matches.sort((a,b)=>(scoreValue(b)??-1)-(scoreValue(a)??-1));
   return matches;
 }
 function create(){
   const state={query:'',channel:'',from:'',to:'',status:'',sort:''};
   let root, els, notify=()=>{}, signature='', delay=0;
   const active=()=>Boolean(clean(state.query)||state.channel||state.from||state.to||state.status);
   const signatureOf=()=>JSON.stringify([clean(state.query),state.channel,state.from,state.to,state.status,state.sort]);
   function invalidate(){
     const next=signatureOf();
     if(next===signature)return;
     signature=next;
     notify();
   }
   function validDates(){
     if(!els)return;
     const invalid=!!(state.from&&state.to&&state.from>state.to);
     els.note.textContent=invalid?'A data inicial deve vir antes da final.':'';
     els.from.setAttribute('aria-invalid',String(invalid));
     els.to.setAttribute('aria-invalid',String(invalid));
     els.reset.disabled=!active()&&!state.sort;
   }
   function mount(container,onChange){
     if(!container||root===container)return;
     root=container;notify=typeof onChange==='function'?onChange:()=>{};
     const doc=container.ownerDocument;
     const make=(tag,text)=>{const n=doc.createElement(tag);if(text)n.textContent=text;return n;};
     const field=(label,control)=>{const n=make('label');n.append(make('span',label),control);return n;};
     const query=make('input');query.type='search';query.placeholder='Buscar pelo título';query.autocomplete='off';
     const channel=make('select'), from=make('input'), to=make('input'), status=make('select'), sort=make('select');
     from.type=to.type='date';
     const option=(key,label)=>{const o=make('option',label);o.value=key;return o;};
     channel.append(option('','Todos'));
     for(const [key,label] of [['','Todos'],['ready','Pronto'],['reedited','Reeditado'],['published','Publicado']])status.append(option(key,label));
     sort.append(option('','Mais recentes'),option('score','Maior qualidade (cortes carregados)'));
     status.title='Pronto: corte original sem versão pronta nem publicação; as outras opções podem se sobrepor.';
     const reset=make('button','Limpar filtros');reset.type='button';reset.className='btn clip-filter-reset';
     const note=make('p');note.className='help clip-filter-note';note.setAttribute('role','status');
     const inputs=make('div');inputs.className='clip-filter-fields';
     inputs.append(field('Título',query),field('Streamer',channel),field('De',from),field('Até',to),field('Status',status),field('Ordenar por',sort),reset);
     root.classList.add('clip-filter-toolbar');
     root.replaceChildren(inputs,note);
     els={query,channel,from,to,status,sort,note,reset,option};
     for(const input of ['query','channel','from','to','status','sort'])els[input].value=state[input];
     query.addEventListener('input',()=>{
       state.query=query.value;validDates();clearTimeout(delay);delay=setTimeout(invalidate,120);
     });
     for(const k of ['channel','from','to','status','sort'])els[k].addEventListener('change',()=>{
       state[k]=els[k].value;clearTimeout(delay);validDates();invalidate();
     });
     reset.addEventListener('click',()=>{
       clearTimeout(delay);
       for(const k of ['query','channel','from','to','status','sort'])state[k]=els[k].value='';
       validDates();invalidate();query.focus();
     });
     signature=signatureOf();validDates();
   }
   function sync(clips){
     if(!els)return;
     const names=new Map();
     for(const clip of clips){
       const label=streamer(clip), key=clean(label);
       if(key&&!names.has(key))names.set(key,label);
     }
     if(state.channel&&!names.has(state.channel)){
       const existing=Array.from(els.channel.options).find(o=>o.value===state.channel);
       names.set(state.channel,existing?.textContent||state.channel);
     }
     const options=[...names].sort((a,b)=>a[1].localeCompare(b[1],'pt-BR'));
     const key=JSON.stringify(options);
     if(els.channel.dataset.options===key)return;
     els.channel.dataset.options=key;
     els.channel.replaceChildren(els.option('','Todos'),...options.map(([k,label])=>els.option(k,label)));
     els.channel.value=state.channel;
   }
   return {mount,sync,active,scoreLabel, signature:signatureOf, filter:clips=>apply(clips,state)};
 }
 return {clean, day, statusOf, scoreValue, scoreLabel, apply, create};
});
