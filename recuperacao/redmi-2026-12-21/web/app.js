'use strict';
const by=id=>document.getElementById(id);
const st={authed:false,busy:false,tab:'monitor',snapshot:null,jobFingerprint:'',clipFingerprint:'',previewFingerprint:'',openedPreviews:new Set(),hasPending:false,showOldClips:false,failedRefresh:0,resumedLocal:false,clipPlayerOpen:false,clipPlayerHistory:false,clipScrollY:0,clipPlayerTrigger:null,currentClip:null,drawerOpen:false,drawerHistory:false};
const ACTIVE=['QUEUED','CONNECTING','CAPTURING','RECONNECTING','ANALYZING','RENDERING','PAUSING'];
const STATUS={QUEUED:'Na fila',CONNECTING:'Conectando',RECONNECTING:'Reconectando',CAPTURING:'Monitorando',ANALYZING:'Analisando',RENDERING:'Editando',DONE:'Concluído',FAILED:'Falhou',STOPPED:'Parado',PAUSING:'Pausando',PAUSED:'Pausado'};
const fmt=x=>Math.floor((x||0)/60)+'m '+Math.round((x||0)%60)+'s';
const el=(tag,text,cls)=>{const e=document.createElement(tag);if(text!==undefined&&text!==null)e.textContent=text;if(cls)e.className=cls;return e};
const btn=(title,cls,handler)=>{const e=el('button',title,cls);e.type='button';e.addEventListener('click',handler);return e};
// Small monochrome SVGs keep action meaning consistent on every Android font.
const ACTION_PATHS={mark:'M12 3l2.8 5.7 6.2.9-4.5 4.4 1 6.2-5.5-3-5.5 3 1-6.2L3 9.6l6.2-.9z',pause:'M8 5v14M16 5v14',stop:'M6 6h12v12H6z',play:'M8 5l12 7-12 7z',target:'M12 2v4m0 12v4M2 12h4m12 0h4M12 6a6 6 0 1 0 0 12 6 6 0 0 0 0-12z',trash:'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7',download:'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',share:'M12 16V3m-5 5 5-5 5 5M5 12H3v9h18v-9h-2',edit:'M4 16l12-12 4 4L8 20H4zM13 7l4 4',link:'M10 7h-3a5 5 0 0 0 0 10h3m4-10h3a5 5 0 0 1 0 10h-3M8 12h8',copy:'M8 8h12v13H8zM16 8V3H3v13h5',clock:'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3 2',check:'M4 12l5 5L20 6',send:'M3 3l18 9-18 9 4-9zM7 12h14',review:'M5 3h14v18H5zM8 8h8m-8 4h8m-8 4h5',external:'M13 3h8v8m0-8L10 14M10 5H4v15h15v-6',expand:'M9 3H3v6m12-6h6v6M3 15v6h6m12-6v6h-6',volume:'M3 9v6h4l5 4V5L7 9zM16 8a6 6 0 0 1 0 8m3-11a10 10 0 0 1 0 14',mute:'M3 9v6h4l5 4V5L7 9zM16 9l6 6m0-6-6 6'};
function actionIcon(name){const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg'),path=document.createElementNS(ns,'path');svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');svg.setAttribute('focusable','false');svg.setAttribute('class','action-icon');path.setAttribute('d',ACTION_PATHS[name]||ACTION_PATHS.review);path.setAttribute('fill','none');path.setAttribute('stroke','currentColor');path.setAttribute('stroke-width','1.8');path.setAttribute('stroke-linecap','round');path.setAttribute('stroke-linejoin','round');svg.append(path);return svg;}
function actionLabel(node,icon,label){node.classList.add('icon-action');if(node.dataset.actionIcon===icon&&node.dataset.actionLabel===label)return node;node.dataset.actionIcon=icon;node.dataset.actionLabel=label;node.replaceChildren(actionIcon(icon),el('span',label,'action-label'));return node;}
function actionButton(icon,label,cls,handler){return actionLabel(btn(label,cls,handler),icon,label);}
function draftDeliveryMessage(row,paused){
 if(row.delivery_mode!=='draft')return '';
 if(row.state==='DRAFT')return 'Rascunho entregue. Abra TikTok → Caixa de entrada e procure a notificação para concluir a edição e publicação.';
 if(row.state==='QUEUED')return paused?'Aguardando envio: envios pausados. Ainda não existe rascunho no TikTok.':'Aguardando a vez na fila. Ainda não existe rascunho confirmado no TikTok.';
 if(row.state==='SUBMITTED')return 'Envio iniciado. Aguardando confirmação de entrega do rascunho.';
 if(row.state==='PUBLISHED')return 'Publicado no TikTok.';
 return 'Entrega do rascunho ainda não confirmada. Confira o estado do envio.';
}
// All app-owned confirmations and input dialogs use the same accessible UI.
let activeAppDialog=null, appDialogSerial=0;
function finishAppDialog(value,fromHistory=false){
 const state=activeAppDialog;if(!state)return;
 if(!fromHistory&&state.hasHistory&&history.state?.cortaLiveDialog===state.id){
  if(state.closing)return;state.closing=true;state.value=value;history.back();return;
 }
 activeAppDialog=null;state.root.classList.add('hidden');state.root.setAttribute('aria-hidden','true');
 state.root.replaceChildren();document.body.classList.remove('app-dialog-open');
 for(const node of state.inerted)node.inert=false;
 if(state.trigger?.isConnected)state.trigger.focus({preventScroll:true});
 state.resolve(state.closing?state.value:value);
}
function appDialog(options){
 if(activeAppDialog)return Promise.resolve(null);
 return new Promise(resolve=>{
  const root=by('appDialog'),trigger=document.activeElement;
  const state={root,trigger,resolve,id:++appDialogSerial,hasHistory:false,closing:false,inerted:[]};activeAppDialog=state;
  const panel=el('section',null,'app-dialog-panel'+(options.danger?' app-dialog-danger':''));
  panel.setAttribute('role','dialog');panel.setAttribute('aria-modal','true');panel.setAttribute('aria-labelledby','appDialogTitle');panel.setAttribute('aria-describedby','appDialogDescription');
  const head=el('header',null,'app-dialog-heading'),symbol=el('div',null,'app-dialog-symbol');
  symbol.append(actionIcon(options.icon||'review'));
  const close=btn('×','app-dialog-close',()=>finishAppDialog(null));close.setAttribute('aria-label','Fechar');
  head.append(symbol,close);
  const title=el('h2',options.title);title.id='appDialogTitle';
  const desc=el('p',options.message||'');desc.id='appDialogDescription';
  const body=el('div',null,'app-dialog-body'),actions=el('footer',null,'app-dialog-actions');
  const cancel=btn(['copy','tools'].includes(options.kind)?'Fechar':'Cancelar','btn',()=>finishAppDialog(null));
  let read=()=>true,focusTarget=cancel;
  const save=actionButton(options.danger?'trash':'check',options.ok||'Confirmar',options.danger?'btn danger':'btn primary',()=>{
   if(state.closing)return;
   const value=read();if(value!==undefined)finishAppDialog(value);
  });
  if(options.kind==='score'){
   const display=el('output',String(options.value)+' pts','app-score-value'),slider=el('input'),number=el('input');
   slider.type='range';slider.min='0';slider.max='100';slider.step='1';slider.value=String(options.value);slider.setAttribute('aria-label','Nota mínima');
   number.type='number';number.min='0';number.max='100';number.step='1';number.inputMode='numeric';number.value=String(options.value);number.setAttribute('aria-label','Digite a nota mínima');
   const line=el('div',null,'app-score-line'),limits=el('div',null,'app-score-limits'),presets=el('div',null,'app-score-presets');
   limits.append(el('span','0 · Mais candidatos'),el('span','100 · Seletivo'));line.append(display,number);
   const valid=()=>/^\d{1,3}$/.test(number.value)&&Number(number.value)<=100;
   function sync(value){number.value=String(value);slider.value=String(value);display.textContent=value+' pts';save.disabled=false;}
   slider.addEventListener('input',()=>sync(slider.value));number.addEventListener('input',()=>{save.disabled=!valid();if(valid()){slider.value=number.value;display.textContent=number.value+' pts'}else display.textContent='— pts';});
   for(const [v,label] of [[60,'Mais clipes'],[80,'Equilibrado'],[90,'Seletivo']]){const b=btn('', 'btn app-score-preset',()=>sync(v));b.append(el('strong',String(v)),el('small',label));presets.append(b)}
   body.append(line,slider,limits,presets,el('small','A qualidade do Gemini é avaliada separadamente.','app-dialog-hint'));
   read=()=>valid()?Number(number.value):undefined;
  }else if(options.kind==='text'||options.kind==='copy'){
   const field=el(options.kind==='copy'?'textarea':'input');field.value=String(options.value??'');field.setAttribute('aria-label',options.fieldLabel||options.title);
   field.className='app-dialog-field';
   if(options.kind==='copy'){field.readOnly=true;field.rows=5;field.addEventListener('focus',()=>field.select());}
   else{field.type=options.inputType||'text';field.maxLength=options.maxLength||2200;field.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();save.click()}})}
   body.append(field);read=()=>field.value;focusTarget=field;
  }
  const clipChrome=options.clipTools?el('div',null,'clip-tools-chrome'):null;
  if(options.kind==='tools')options.build(body,clipChrome);
  if(['copy','tools'].includes(options.kind)){actions.append(cancel)}else actions.append(cancel,save);
  if(clipChrome){
   panel.classList.add('clip-tools-dialog');head.replaceChildren(title,close);
   clipChrome.prepend(head,desc);panel.append(clipChrome,body);
   focusTarget=close;
  }else panel.append(head,title,desc,body,actions);
  root.replaceChildren(panel);root.classList.remove('hidden');root.setAttribute('aria-hidden','false');
  document.body.classList.add('app-dialog-open');
  for(const node of document.body.children){if(node!==root&&node.tagName!=='SCRIPT'&&!node.inert){node.inert=true;state.inerted.push(node)}}
  root.onclick=e=>{if(e.target===root)finishAppDialog(null)};
  try{history.pushState({...history.state,cortaLiveDialog:state.id},'','#dialog-'+state.id);state.hasHistory=true}catch(e){}
  focusTarget.focus({preventScroll:true});
  if(options.kind==='copy')focusTarget.select();
 });
}
async function appConfirm(title,message,ok='Confirmar',danger=false,icon='review'){
 return (await appDialog({title,message,ok,danger,icon}))===true;
}
function appInput(title,message,value,extra={}){
 return appDialog({title,message,value,kind:'text',ok:'Salvar',icon:'edit',...extra});
}
function appScore(value){
 return appDialog({title:'Nota mínima dos cortes',message:'Defina a nota mínima para os cortes automáticos. Ela filtra destaques com potencial para vídeos curtos, mas não garante visualizações ou viralização.',kind:'score',value,ok:'Salvar nota',icon:'target'});
}
function appDialogKeydown(e){
 if(!activeAppDialog)return false;
 if(e.key==='Escape'){e.preventDefault();finishAppDialog(null);return true}
 if(e.key==='Tab'){
  const items=Array.from(activeAppDialog.root.querySelectorAll('button:not([disabled]),input:not([disabled]),textarea,select,a[href]')).filter(node=>!node.closest('[hidden]'));
  if(items.length){const first=items[0],last=items[items.length-1];if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus()}else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus()}}
 }
 return true;
}
const studioOpenHelp=new Set();
function studioHelp(label,content,key=''){
 const details=el('details',null,'studio-help'),summary=el('summary','?'),body=el('div',null,'studio-help-body');
 summary.setAttribute('aria-label',label);summary.title=label;
 if(typeof content==='string')body.textContent=content;else body.append(content);
 details.append(summary,body);
 if(key){details.open=studioOpenHelp.has(key);details.addEventListener('toggle',()=>{if(!details.isConnected)return;if(details.open)studioOpenHelp.add(key);else studioOpenHelp.delete(key)});}
 return details;
}
function publisherMetrics(counts){
 const metrics=by('publisherCounts');metrics.replaceChildren();
 for(const [label,n,icon] of [['Revisão',(counts.REVIEW||0)+(counts.READY||0),'review'],['Na fila',counts.QUEUED||0,'clock'],['Enviados',(counts.SUBMITTED||0)+(counts.DRAFT||0),'send'],['Publicados',counts.PUBLISHED||0,'check']]){
  const tile=el('div',null,'publisher-metric');tile.append(actionIcon(icon),el('strong',String(n)),el('small',label));metrics.append(tile);
 }
}
const notify=(message,isError=false)=>{const toast=by('toast');toast.textContent=message;toast.classList.toggle('error-toast',isError);toast.classList.remove('hidden');setTimeout(()=>toast.classList.add('hidden'),3800)};
async function api(path,method='GET',data,timeoutMs=method==='GET'?12000:30000){
 const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),timeoutMs);
 try{
  const r=await fetch(path,{method,credentials:'same-origin',signal:controller.signal,headers:{'Content-Type':'application/json'},body:data===undefined?undefined:JSON.stringify(data)});
  const out=await r.json().catch(()=>({error:'Resposta inválida do servidor'}));
  if(r.status===401)login();
  if(!r.ok){const err=new Error(out.error||'Falha na comunicação');err.status=r.status;throw err}
  return out;
 }catch(e){if(e.name==='AbortError')throw new Error(method==='GET'?'O motor demorou a responder. Tentando novamente.':'Resposta não confirmada. Confira o estado antes de repetir a ação.');throw e}
 finally{clearTimeout(timer)}
}
function login(){st.authed=false;by('main').classList.add('hidden');by('login').classList.remove('hidden')}
function ready(){st.authed=true;by('login').classList.add('hidden');by('main').classList.remove('hidden')}
const TAB_NAMES=['monitor','live','clips','studio','machine','channels','pokeidle','cloud','publisher','sent','settings'];
const kickFavKey='cortalive.kick.favorites.v1';
function kickSlug(v){
 let t=String(v||'').trim().toLowerCase();
 if(t.startsWith('https://')){
   try{
    const u=new URL(t); if(!['kick.com','www.kick.com'].includes(u.hostname)||u.username||u.password||u.port)return '';
    t=u.pathname.replace(/^\//,'').replace(/\/$/,'');
   }catch(_){return ''}
 }
 t=t.replace(/^@/,'');
 return /^[a-z0-9_-]{1,25}$/.test(t)?t:'';
}
let kickFavorites=[];
try{const a=JSON.parse(localStorage.getItem(kickFavKey)||'[]');if(Array.isArray(a))kickFavorites=[...new Set(a.map(kickSlug).filter(Boolean))].slice(0,12)}catch(_){}
const kickFavRows=new Map();
let kickPopularRows=[],kickFound=null,kickFindSequence=0;
function kickBubbleRows(){
 const wanted=new Set(kickFavorites);
 return [...kickFavorites.map(k=>kickFavRows.get(k)).filter(x=>x?.live===true),
   ...kickPopularRows.filter(x=>!wanted.has(x.slug)||!kickFavRows.has(x.slug))].slice(0,24);
}
function kickLookup(slugs){
 return api('/api/kick/oauth/channels?'+slugs.map(s=>'slug='+encodeURIComponent(s)).join('&'),'GET',undefined,30000);
}
function kickChangeFavorite(row,remove=false){
 if(remove&&!kickFavorites.includes(row.slug))return;
 if(!remove&&kickFavorites.includes(row.slug))return;
 if(!remove&&kickFavorites.length>=12){by('kickFindStatus').textContent='Você pode salvar até 12 favoritos neste aparelho.';return;}
 const next=remove?kickFavorites.filter(k=>k!==row.slug):[...kickFavorites,row.slug];
 try{localStorage.setItem(kickFavKey,JSON.stringify(next))}catch(_){by('kickFindStatus').textContent='Não foi possível guardar os favoritos no aparelho.';return;}
 kickFavorites=next;
 if(!remove)kickFavRows.set(row.slug,row);
 drawKickFavorites();drawKickBubbles(true);
 by('kickFindStatus').textContent=remove?'Canal removido dos favoritos.':(row.live?'Favorito adicionado.':'Favorito salvo. Aparece nas bolinhas quando entrar ao vivo.');
}
function drawKickFavorites(){
 const list=by('kickFavoritesList'), result=by('kickFindResult');
 if(!list||!result)return;
 list.replaceChildren();result.replaceChildren();
 if(kickFound){
   const row=kickFound,already=kickFavorites.includes(row.slug);
   result.append(el('span','@'+row.slug+' · '+(row.live?'Ao vivo':'Offline'),'help'));
   const save=btn(already?'Já é favorito':'★ Favoritar','btn');
   save.type='button';save.disabled=already;save.onclick=()=>kickChangeFavorite(row);result.append(save);
 }
 for(const slug of kickFavorites){
   const row=kickFavRows.get(slug)||{slug};
   const wrap=el('div',null,'kick-fav-row'), remove=btn('Remover','subtle');
   remove.type='button';remove.setAttribute('aria-label','Remover @'+slug+' dos favoritos');
   remove.onclick=()=>kickChangeFavorite(row,true);
   wrap.append(el('span','@'+slug+(row.live?' · Ao vivo':''),'help'),remove);list.append(wrap);
 }
}
async function findKickChannel(event){
 event.preventDefault();
 const slug=kickSlug(by('kickFindInput').value), i=++kickFindSequence, status=by('kickFindStatus');
 kickFound=null;drawKickFavorites();
 if(!slug){status.textContent='Digite o @ exato ou cole o link do canal da Kick.';return;}
 status.textContent='Procurando @'+slug+'…';
 try{
   const data=await kickLookup([slug]);if(i!==kickFindSequence)return;
   kickFound=data.channels?.find(x=>x.slug===slug)||null;
   if(kickFound){kickFavRows.set(slug,kickFound);status.textContent=''}
   else status.textContent='Não encontrei esse @. Confira o nome que aparece no link da Kick.';
   drawKickFavorites();
 }catch(error){if(i===kickFindSequence)status.textContent=error.message;}
}
function drawKickBubbles(force=false){
 const list=by('kickPopularList');
 if(!list||(!force&&list.contains(document.activeElement)))return;
 const before=list.scrollLeft;
 const next=kickBubbleRows().map(x=>{
   const b=btn(x.slug.slice(0,1).toUpperCase(),'kick-popular-bubble'+(kickFavorites.includes(x.slug)?' kick-fav-bubble':''));
   b.type='button';b.title='@'+x.slug;b.setAttribute('aria-label','Assistir @'+x.slug);
   b.setAttribute('aria-pressed',String(popularActive===x.slug));
   if(typeof x.avatar==='string'&&/^https:\/\/files\.kick\.com\/images\/[A-Za-z0-9_./-]+$/.test(x.avatar)){
     const image=el('img');image.alt='';image.referrerPolicy='no-referrer';image.decoding='async';
     image.onerror=()=>image.remove();image.src=x.avatar;b.append(image);
   }
   b.onclick=()=>playKickPopular(x.slug,b);
   return b;
 });
 list.replaceChildren(...next);list.scrollLeft=before;
}
let popularLoading=false,popularNext=0,popularActive=null,popularTimer=0;
function closeKickPopular(){
 const player=by('kickPopularPlayer');if(!player)return;
 player.querySelector('.liveplayer')?.liveSourceDispose?.();
 player.replaceChildren();player.hidden=true;
 popularActive=null;
 by('kickPopularList')?.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed','false'));
}
function playKickPopular(slug,trigger){
 if(!/^[a-z0-9_-]{1,25}$/.test(slug))return;
 const player=by('kickPopularPlayer');
 if(popularActive===slug){closeKickPopular();return;}
 closeKickPopular();
 popularActive=slug;trigger.setAttribute('aria-pressed','true');player.hidden=false;
 const card=el('article',null,'livecard'),heading=el('div',null,'livehead');
 heading.append(el('strong','@'+slug),actionButton('close','Fechar','btn',()=>{closeKickPopular();trigger.focus()}));
 const frame=el('div',null,'liveplayer'), tools=el('div',null,'action-grid');
 const start=()=>{
   frame.liveSourceDispose?.();
   const failed=()=>frame.replaceChildren(el('p','Não deu para reproduzir esta live agora.','help'));
   if(!window.CortaLiveLiveQuality?.play){failed();return;}
   window.CortaLiveLiveQuality.play(frame,{publicSlug:slug},failed,()=>{});
 };
 tools.append(actionButton('play','Reproduzir','btn',start),actionButton('monitor','Monitorar','btn',()=>{
   tab('monitor'); const url=by('url');url.value='https://kick.com/'+slug;url.focus();
 }));
 card.append(heading,frame,tools);if(location.origin==='http://127.0.0.1:8766')card.append(kickCommentPanel(slug));player.append(card);start();
}
async function loadKickPopular(force=false){
 const panel=by('kickPopular');if(!panel||location.origin!=='http://127.0.0.1:8766'||st.tab!=='live'||popularLoading||(!force&&Date.now()<popularNext))return;
 panel.hidden=false;popularLoading=true;
 const list=by('kickPopularList'),status=by('kickPopularStatus'),refresh=by('kickPopularRefresh');
 refresh.disabled=true;
 if(!list.firstElementChild)status.textContent='Carregando as lives da Kick…';
 try{
   const checked=[...kickFavorites];
   const [popular, favorites]=await Promise.allSettled([
     api('/api/kick/oauth/popular','GET',undefined,30000),
     checked.length?kickLookup(checked):Promise.resolve({channels:[]})
   ]);
   if(popular.status==='fulfilled'){
     const rows=popular.value.channels;
     kickPopularRows=(Array.isArray(rows)?rows:[]).slice(0,12).filter(x=>x?.slug&&kickSlug(x.slug)===x.slug);
   }
   for(const slug of checked)kickFavRows.delete(slug);
   if(favorites.status==='fulfilled'){
     for(const row of favorites.value.channels||[])if(checked.includes(row.slug))kickFavRows.set(row.slug,row);
   }
   if(st.tab==='live'){
     drawKickFavorites();drawKickBubbles();
     status.textContent=kickBubbleRows().length?'':popular.status==='rejected'?'Não consegui carregar as lives da Kick agora.':'Nenhuma live em português disponível agora.';
   }
   popularNext=Date.now()+75000;
 }catch(error){popularNext=Date.now()+30000;if(st.tab==='live')status.textContent=error.message}
 finally{popularLoading=false;refresh.disabled=false;}
}
function tab(name){if(name!=='live'&&document.body.classList.contains('live-wide-active'))exitLandscape();if(name!=='studio')window.CortaLiveStudio?.leave();if(!TAB_NAMES.includes(name))name='monitor';st.tab=name;try{sessionStorage.setItem('cortalive.activeTab',name)}catch(e){}document.querySelectorAll('[data-menu-tab]').forEach(b=>{const active=b.dataset.menuTab===name;b.classList.toggle('selected',active);if(active)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current')});document.querySelectorAll('.tabpage').forEach(t=>t.classList.toggle('hidden',t.id!=='tab-'+name));if(name==='live'){renderPreviews(st.snapshot||{jobs:[]});loadKickPopular();if(!popularTimer)popularTimer=setInterval(loadKickPopular,80000)}else{clearInterval(popularTimer);popularTimer=0;closeKickPopular();}if(name==='channels')renderChannels(st.snapshot||{channels:[]});if(name!=='publisher')closePublisherReview();if(['publisher','sent'].includes(name)){pubRenderRows();loadPublisher();}if(name==='settings')loadGeminiSettings();if(name==='studio')window.CortaLiveStudio?.enter();}
let drawerOpener=null;
function openDrawer(trigger=by('menuButton')){drawerOpener=trigger;if(st.drawerOpen)return;const drawer=by('sideDrawer'),backdrop=by('menuBackdrop');st.drawerOpen=true;drawer.classList.remove('hidden');backdrop.classList.remove('hidden');drawer.setAttribute('aria-hidden','false');backdrop.setAttribute('aria-hidden','false');by('menuButton').setAttribute('aria-expanded','true');by('shellMore')?.setAttribute('aria-expanded','true');document.body.classList.add('drawer-open');if(!st.drawerHistory){history.pushState({cortaLiveDrawer:true},'','#menu');st.drawerHistory=true}by('menuClose').focus({preventScroll:true})}
function closeDrawer(fromHistory=false){if(!st.drawerOpen)return;st.drawerOpen=false;by('sideDrawer').classList.add('hidden');by('menuBackdrop').classList.add('hidden');by('sideDrawer').setAttribute('aria-hidden','true');by('menuBackdrop').setAttribute('aria-hidden','true');by('menuButton').setAttribute('aria-expanded','false');by('shellMore')?.setAttribute('aria-expanded','false');document.body.classList.remove('drawer-open');(drawerOpener||by('menuButton')).focus({preventScroll:true});drawerOpener=null;if(st.drawerHistory&&!fromHistory){st.drawerHistory=false;history.back()}else st.drawerHistory=false}
by('menuButton').addEventListener('click',()=>st.drawerOpen?closeDrawer():openDrawer());by('shellMore')?.addEventListener('click',e=>st.drawerOpen?closeDrawer():openDrawer(e.currentTarget));by('menuClose').addEventListener('click',()=>closeDrawer());by('menuBackdrop').addEventListener('click',e=>{if(e.target===by('menuBackdrop'))closeDrawer()});
document.querySelectorAll('[data-menu-tab]').forEach(button=>button.addEventListener('click',()=>{tab(button.dataset.menuTab);closeDrawer()}));

const PUB_STATES={REVIEW:'Aguardando revisão',READY:'Aguardando autorização',QUEUED:'Agendado na fila',HOLD:'Conferir envio',SUBMITTED:'Enviado ao Zernio',PUBLISHED:'Publicado',FAILED:'Falhou',DRAFT:'Rascunho entregue · finalize no TikTok',INVALID:'Revisar novamente',EXPIRED:'Aprovação expirada'};
const PUB_ANALYSIS={PENDING:'Na fila de análise do áudio',RUNNING:'Analisando áudio…',DEFERRED:'Análise local adiada · aguardando recursos disponíveis',RETRY:'Nova tentativa de análise pendente',FAILED:'Falha na análise · revisão manual',MANUAL:'Sem contexto suficiente · revise o áudio',READY:'Contexto disponível'};
const PUB_SERVICE={ACTIVE:'Análise automática ativa',PAUSED:'Análise pausada',OFFLINE:'Analisador parado',UNKNOWN:'Estado do analisador indisponível'};
function pubAnalysisLabel(row){
 if(row.analysis_phase==='REMOTE_ANALYSIS')return 'Análise complementar na VPS';
 if(row.analysis_phase==='REMOTE_REVIEW')return 'Gemini concluído · revisão manual necessária';
 if(row.gemini_review_required&&!row.audio_ready)return 'Gemini concluído · revisão complementar necessária';
 if(row.context==='gemini')return 'Sugestão Gemini pronta · revise antes de autorizar';
 const phases={EXTRACTING:'Extraindo áudio',TRANSCRIBING:'Transcrevendo áudio',FINALIZING:'Finalizando descrição',VISUAL:'Lendo textos do vídeo · etapa visual',STARTING:'Iniciando análise',WAITING_ENGINE:'Aguardando renderização de um corte',OFFLINE:'Analisador parado',PAUSED:'Análise pausada',UNKNOWN:'Estado indisponível'};
 return phases[row.analysis_phase]||PUB_ANALYSIS[row.analysis_state]||'Aguardando análise do áudio';
}
function pubDuration(ms){
 const seconds=Math.max(0,Math.round((Number(ms)||0)/1000));
 return seconds<60?seconds+'s':Math.floor(seconds/60)+'m '+String(seconds%60).padStart(2,'0')+'s';
}
function pubProgress(row){
 const geminiDone=row.gemini_analysis?.state==='DONE'&&!!row.gemini_analysis?.result;
 const remotePending=row.analysis_phase==='REMOTE_ANALYSIS';
 const reviewRequired=geminiDone&&row.gemini_review_required&&!row.audio_ready&&!remotePending;
 const percent=reviewRequired?100:Math.max(0,Math.min(100,Number(row.analysis_percent)||0));
 const wrap=el('div',null,'audio-progress'),line=el('div',null,'audio-progress-label');
 const label=remotePending?'Análise na VPS · aguardando resultado':reviewRequired?'Gemini concluído · revisão necessária':row.gemini_ready?'Sugestão contextual Gemini pronta · revise antes de autorizar':row.audio_ready?(row.analysis_state==='MANUAL'?'Áudio concluído · requer revisão manual':'Áudio analisado'):pubAnalysisLabel(row);
 line.append(el('span',label),el('strong',percent+'%'));
 const bar=el('progress');bar.max=100;bar.value=percent;bar.setAttribute('aria-label',reviewRequired?'Progresso Gemini':'Progresso da análise do áudio');
 wrap.append(line,bar);
 if(reviewRequired){wrap.append(el('small',row.analysis_phase==='REMOTE_REVIEW'?'A análise remota terminou, mas o filtro de qualidade exige revisão manual.':'Resultado recebido. O filtro de qualidade exige análise complementar antes de liberar a publicação.','help'));if(row.analysis_phase==='WAITING_ENGINE')wrap.append(el('small','Análise local aguardando renderização.','help'));else if(row.analysis_state==='DEFERRED'&&row.analysis_phase!=='REMOTE_REVIEW')wrap.append(el('small','Análise local aguardando recursos disponíveis.','help'));}
 if(row.gemini_model||row.gemini_error||row.gemini_elapsed){
  const names={UPLOAD:'envio',FILE_PROCESSING:'processamento',GENERATION:'geração',CLEANUP:'limpeza'};
  const pieces=[];
  if(row.gemini_model)pieces.push('Gemini '+row.gemini_model);
  if(row.gemini_stage&&row.gemini_stage!=='PENDING')pieces.push(row.gemini_stage==='COMPLETE'?'concluído':'etapa: '+(names[row.gemini_stage]||'análise'));
  for(const [stage,metric] of Object.entries(row.gemini_metrics||{})){const state=metric.state==='FAILED'?' · falhou':metric.state==='RUNNING'?' · em andamento':'';pieces.push((names[stage]||'etapa')+' '+pubDuration(metric.duration_ms)+state)}
  if(row.gemini_elapsed)pieces.push('total '+pubDuration(row.gemini_elapsed));
  if(pieces.length)wrap.append(el('small',pieces.join(' · '),'gemini-progress-meta'));
  if(row.gemini_error)wrap.append(el('small','Gemini: '+row.gemini_error,'gemini-progress-error'));
 }
 return wrap;
}
let pubLoading=false,pubPaused=null,pubPauseBusy=false,pubPauseEpoch=0,pubMinScore=null,pubMinBusy=false,pubMinEpoch=0,pubReviewVersion=0,pubRows=[],pubSignature='';
const pubThumbs=new Map();
let pubPreviewBusy=false,pubThumbObserver=null,pubThumbQueue=Promise.resolve();
const pubThumbPending=new Map();
function pubGetThumbnail(id){
 if(pubThumbs.has(id))return Promise.resolve(pubThumbs.get(id));
 if(pubThumbPending.has(id))return pubThumbPending.get(id);
 const task=pubThumbQueue.then(()=>pubThumbnail(id));
 pubThumbQueue=task.catch(()=>{});
 pubThumbPending.set(id,task);
 task.then(()=>pubThumbPending.delete(id),()=>pubThumbPending.delete(id));
 return task;
}
async function pubCopyCaption(value){
 const text=String(value||'').trim();
 if(!text){notify('Descrição indisponível.',true);return;}
 try{if(navigator.clipboard?.writeText){await navigator.clipboard.writeText(text);notify('Descrição e hashtags copiadas.');return;}}catch(e){}
 const field=el('textarea');field.value=text;field.readOnly=true;field.style.cssText='position:fixed;left:0;top:0;opacity:0.01;width:1px;height:1px';document.body.append(field);
 field.focus();field.select();field.setSelectionRange(0,text.length);
 let ok=false;try{ok=document.execCommand('copy')}catch(e){}finally{field.remove()}
 if(ok)notify('Descrição e hashtags copiadas.');
 else {await appDialog({title:'Descrição e hashtags',message:'Selecione o texto abaixo e copie para colar no TikTok.',kind:'copy',value:text,icon:'copy'});}
}
function pubPending(row){return ['REVIEW','READY'].includes(row.state)}
function pubScoreEligible(row){return row.publication_eligible===true&&Number(row.publication_score??row.score)>Number(row.publication_min_score??85)}
function pubCanSchedule(row){return pubPending(row)&&row.audio_ready===true&&pubScoreEligible(row)}
function pubQualityState(row){
 if(row.editorial_state==='UNCERTAIN')return 'uncertain';
 if(pubScoreEligible(row))return 'eligible';
 if(row.editorial_state==='REVIEWED'&&row.publication_score!=null&&Number(row.publication_score)<=Number(row.publication_min_score??85))return 'low';
 return 'pending';
}
function pubQualityCounts(rows){
 const counts={pending:0,uncertain:0,low:0,eligible:0};
 for(const row of rows)if(pubPending(row))counts[pubQualityState(row)]++;
 return counts;
}
function pubQualityLabel(row){
 const quality=pubQualityState(row);
 if(quality==='pending')return 'Aguardando nota editorial';
 if(quality==='uncertain')return 'Avaliação incerta · não liberado';
 return Number(row.publication_score).toFixed(1)+' pts de qualidade'+(quality==='low'?' · não liberado':'');
}
function pubFilterRows(rows,filter,streamer){
 return rows.filter(r=>(!streamer||r.source_name===streamer)&&
  (filter==='all'||(filter==='review'&&pubCanSchedule(r))||
   (filter==='analysis'&&pubPending(r)&&(pubQualityState(r)==='pending'||['PENDING','RUNNING','DEFERRED','RETRY'].includes(r.analysis_state)))||
   (filter==='quality_uncertain'&&pubPending(r)&&pubQualityState(r)==='uncertain')||
   (filter==='quality_low'&&pubPending(r)&&pubQualityState(r)==='low')||
   (filter==='context'&&pubCanSchedule(r)&&['conservative','short_speech','visual','transcript','title','local_ai'].includes(r.context))||
   (filter==='queue'&&['QUEUED','SUBMITTED'].includes(r.state))||
   (filter==='published'&&r.state==='PUBLISHED')||
   (filter==='attention'&&(['HOLD','FAILED','DRAFT','INVALID','EXPIRED'].includes(r.state)||(pubPending(r)&&(['FAILED','MANUAL'].includes(r.analysis_state)||r.gemini_review_required))))));
}
async function pubThumbnail(id){
 if(pubThumbs.has(id))return pubThumbs.get(id);
 if(pubPreviewBusy)throw new Error('Outra prévia está sendo carregada.');
 pubPreviewBusy=true;
 const video=el('video');video.muted=true;video.playsInline=true;video.preload='auto';
 try{
  const image=await new Promise((resolve,reject)=>{
   const timer=setTimeout(()=>best?resolve(best):reject(new Error('Prévia indisponível.')),18000);
   function finish(error,value){clearTimeout(timer);error?reject(error):resolve(value)}
   video.addEventListener('error',()=>finish(new Error('Vídeo indisponível.')),{once:true});
   let times=[],index=0,best=null,bestScore=-Infinity;
   video.addEventListener('loadedmetadata',()=>{
    const d=video.duration||1;times=[.08,.22,.42,.65,.82].map(f=>Math.max(.05,Math.min(d-.05,d*f)));
    try{video.currentTime=times[0]}catch(e){finish(e)}
   },{once:true});
   video.addEventListener('seeked',()=>{
    try{
     if(!video.videoWidth||!video.videoHeight)throw new Error('Quadro indisponível.');
     const canvas=document.createElement('canvas');canvas.width=120;canvas.height=Math.max(1,Math.min(240,Math.round(120*video.videoHeight/video.videoWidth)));
     const ctx=canvas.getContext('2d',{willReadFrequently:true});ctx.drawImage(video,0,0,canvas.width,canvas.height);
     const p=ctx.getImageData(0,0,canvas.width,canvas.height).data;
     let sum=0,sq=0,edges=0,n=0,black=0,bright=0;
     for(let y=2;y<canvas.height-2;y+=2)for(let x=2;x<canvas.width-2;x+=2){
      const k=(y*canvas.width+x)*4,v=(p[k]+p[k+1]+p[k+2])/3;
      const prev=(p[k-8]+p[k-7]+p[k-6])/3;
      sum+=v;sq+=v*v;edges+=Math.abs(v-prev);n++;if(v<24)black++;if(v>246)bright++;
     }
     const avg=sum/n,contrast=Math.sqrt(Math.max(0,sq/n-avg*avg));
     const score=contrast*.65+edges/n*1.6-80*(black+bright)/n-Math.abs(avg-125)*.12-index*.7;
     if(score>bestScore){bestScore=score;best=canvas.toDataURL('image/jpeg',.78)}
     index++;if(index<times.length){video.currentTime=times[index]}else{finish(null,best)}
    }catch(e){best?finish(null,best):finish(e)}
   });
   video.src='/api/clips/'+encodeURIComponent(id)+'/video';
  });
  if(pubThumbs.size>=40)pubThumbs.delete(pubThumbs.keys().next().value);
  pubThumbs.set(id,image);return image;
 }finally{video.pause();video.removeAttribute('src');video.load();pubPreviewBusy=false}
}
function publicationBadge(){const badge=el('span','✓ Publicado','clip-published-badge');badge.setAttribute('aria-label','Publicação confirmada no TikTok');return badge;}
function pubPreviewButton(row){
 if(row.local_available===false){const box=el('div','✓','publication-no-media');box.setAttribute('aria-label','Arquivo local removido');return box;}
 const button=btn('▶','btn',async()=>{
  button.disabled=true;
  try{const url=await pubGetThumbnail(row.id);show(url)}
  catch(e){notify(e.message,true)}
  finally{button.disabled=false}
 });
 button.setAttribute('aria-label','Carregar miniatura do clipe');
 button.style.cssText='width:62px;min-width:62px;height:92px;padding:0;overflow:hidden;border-radius:9px;background:#0b1521';
 function show(url){const image=el('img');image.src=url;image.alt='Prévia do clipe';image.style.cssText='width:100%;height:100%;object-fit:contain';button.replaceChildren(image)}
 if(pubThumbs.has(row.id))show(pubThumbs.get(row.id));
 else{
  button.dataset.thumbId=row.id;
  if(pubThumbObserver)pubThumbObserver.observe(button);
 }
 return button;
}
function pubLiveGroups(rows){
 const groups=new Map();
 for(const row of rows){
  if(!pubCanSchedule(row)||!row.live_id||!(/^[a-f0-9]{64}$/).test(row.review_digest||''))continue;
  let group=groups.get(row.live_id);
  if(!group){group={live_id:row.live_id,name:row.source_name||'Live',rows:[]};groups.set(row.live_id,group)}
  group.rows.push(row);
 }
 return [...groups.values()];
}
function pubRenderRows(){
 const sent=st.tab==='sent';
 const list=by(sent?'sentList':'publisherList'),filter=sent?'all':by('publisherFilter').value,streamer=sent?'':by('publisherStreamer').value;
 const pool=pubRows.filter(r=>sent?['PUBLISHED','DRAFT'].includes(r.state):!['PUBLISHED','DRAFT'].includes(r.state));
 const qualityFilter=['quality_uncertain','quality_low','attention'].includes(filter);
 const relevant=sent||qualityFilter?pool:pool.filter(r=>!pubPending(r)||['eligible','pending'].includes(pubQualityState(r)));
 const rows=pubFilterRows(relevant,filter,streamer);
 if(!sent)rows.sort((a,b)=>Number(b.publication_score??(b.editorial_state?0:b.score))-Number(a.publication_score??(a.editorial_state?0:a.score))||Number(a.created)-Number(b.created));
 const signature=JSON.stringify([sent,filter,streamer,pubPaused,rows]);
 if(signature===pubSignature)return;
 pubSignature=signature;
 if(pubThumbObserver)pubThumbObserver.disconnect();
 if(typeof IntersectionObserver!=='undefined'){
  pubThumbObserver=new IntersectionObserver(entries=>{
   for(const entry of entries){
    if(!entry.isIntersecting)continue;
    const button=entry.target;
    pubThumbObserver.unobserve(button);
    if(['publisher','sent'].includes(st.tab)&&button.isConnected)button.click();
   }
  },{rootMargin:'0px',threshold:0.15});
 }
 list.style.cssText='display:grid;grid-template-columns:minmax(0,1fr);gap:10px';list.replaceChildren();
 by(sent?'sentVisibleCount':'publisherVisibleCount').textContent=rows.length+' de '+relevant.length+' clipes carregados';
 if(!sent){
  for(const group of pubLiveGroups(rows)){
   const panel=el('article',null,'cloud-panel');panel.style.cssText='padding:12px;display:flex;flex-direction:column;gap:8px;border:1px solid #1c9d82';
   panel.append(el('strong','Live de '+group.name),el('small',group.rows.length+' cortes preparados nesta live','help'));
   const count=Math.min(group.rows.length,100);
   panel.append(btn('Revisar '+count+(count===1?' corte':' cortes')+' desta live','primary',()=>openPublisherBatch(group.live_id,group.rows.slice(0,100))));
   if(group.rows.length>100)panel.append(el('small','Lotes de até 100; os demais continuam na revisão.','help'));
   list.append(panel);
  }
 }
 for(const row of rows){
   const card=el('article',null,'cloud-panel publisher-card');
   card.style.cssText='padding:12px;margin:0;display:flex;flex-direction:column;gap:8px';
   const body=el('div');body.style.cssText='display:flex;align-items:flex-start;gap:10px';
   body.append(pubPreviewButton(row));
   const info=el('div');info.style.cssText='min-width:0;flex:1;display:flex;flex-direction:column;gap:5px';
   const heading=el('div');heading.style.cssText='display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap';
   const seconds=Math.round(Number(row.duration)||0);
   heading.append(el('strong',row.source_name||'Clipe'),el('small',Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0')+' · '+(row.editorial_state?pubQualityLabel(row):Number(row.score).toFixed(1)+' pts de atividade')));
   const platform=clipPlatformName(row);if(platform!=='Plataforma desconhecida')info.append(el('small',platform,'clip-platform'));
   const description=el('p',(!row.series_title&&(row.context==='transcript_only'||row.context==='missing'))?((row.fallback_caption||'').split('\n')[0]+' · '+pubAnalysisLabel(row)):row.caption);
   description.style.cssText='margin:0;white-space:pre-line;overflow-wrap:anywhere;font-size:.9em;line-height:1.4;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:3;overflow:hidden';
   const state=el('small',pubPending(row)?(pubCanSchedule(row)?(row.analysis_state==='MANUAL'?'Descrição requer revisão':'Pronto para revisão'):''):(PUB_STATES[row.state]||row.state));state.style.color=row.state==='PUBLISHED'?'#10d6a2':'#a6c5d5';
   info.append(heading);if(row.publication_confirmed===true&&row.state==='PUBLISHED')info.append(publicationBadge());if(row.local_available===false)info.append(el('small','Arquivo removido do celular','help'));info.append(description);if(row.editorial_reason)info.append(el('small',row.editorial_reason,'help'));if(row.local_available!==false){const a=row.virtual_audience;if(a&&a.viewers===100){const title=a.score==null?'Público Virtual · evidência insuficiente':'Público Virtual · '+a.score+'/100'+(a.state==='PARTIAL'?' · parcial':'');const label=el('small',title,'help');label.style.cssText='color:#69d9c2;font-weight:700';info.append(label);if(a.hook_score!=null)info.append(el('small','Gancho 0–3s: '+a.hook_score+'/100','help'));const details=el('div');details.append(el('small','Simulação heurística de 100 perfis, não previsão de visualizações. Não altera a nota editorial.','help'));for(const m of (a.suggestions||[]))details.append(el('p',m));if(Array.isArray(a.profiles)&&a.profiles.length){details.append(el('small','Perfis simulados (20 por grupo)','help'));for(const p of a.profiles)details.append(el('small',p.name+': '+p.score+'/100','help'));}if(Array.isArray(a.timeline)&&a.timeline.length){details.append(el('small','Trechos de atenção estimada','help'));for(const p of a.timeline)details.append(el('small',Math.round(p.start)+'–'+Math.round(p.end)+'s · '+p.score+'/100 · '+p.reason,'help'));}info.append(studioHelp('Análise do Público Virtual',details,'audience:'+row.id));}else if(pubPending(row))info.append(el('small','Público Virtual · aguardando avaliação','help'));}if(state.textContent)info.append(state);body.append(info);card.append(body);if(pubPending(row))card.append(pubProgress(row));
   if(row.note){if(['HOLD','FAILED','INVALID','EXPIRED'].includes(row.state))card.append(el('small',row.note,'error'));else card.append(studioHelp('Detalhes da publicação',row.note,'publication:'+row.id));}
   const actions=el('div',null,'publisher-actions action-grid');
   if(pubCanSchedule(row))actions.append(actionButton('review','Revisar e agendar','primary',()=>openPublisherReview(row)));
   else if(pubPending(row)&&row.gemini_review_required&&row.gemini_analysis?.result){
    const result=row.gemini_analysis.result,details=el('div');
    details.append(el('p','Sugestões geradas pela IA. Confira o vídeo; ainda não estão aprovadas para publicação.'));
    for(const title of (Array.isArray(result.titles)?result.titles:[]))if(typeof title==='string')details.append(el('p',title));
    if(typeof result.caption==='string')details.append(el('p',result.caption));
    if(Array.isArray(result.hashtags))details.append(el('p',result.hashtags.join(' ')));
    card.append(studioHelp('Sugestões Gemini',details,'gemini-review:'+row.id));
   }
   if(row.delivery_mode==='draft'&&!pubPending(row)){card.append(el('small','Modo: rascunho assistido'),el('p',draftDeliveryMessage(row,pubPaused),'draft-delivery-note'));if(row.caption)actions.append(actionButton('copy','Copiar descrição e hashtags','btn',()=>pubCopyCaption(row.caption)));}
   if(row.post_url){try{const u=new URL(row.post_url);if(u.protocol==='https:'&&['www.tiktok.com','tiktok.com'].includes(u.hostname)){const a=actionLabel(el('a',null,'btn'),'external','Ver no TikTok');a.href=u.href;a.rel='noopener noreferrer';a.target='_blank';actions.append(a)}}catch(e){}}
   if(row.local_available!==false&&!['HOLD','SUBMITTED'].includes(row.state))actions.append(actionButton('trash',sent?'Excluir do celular':'Excluir clipe','btn danger',async()=>{await deleteLocalClip(row.id,sent)}));
   if(actions.childElementCount)card.append(actions);list.append(card);
 }
 if(!rows.length)list.append(el('p',sent?'Nenhum vídeo publicado ou rascunho entregue salvo.':'Nenhum clipe neste filtro.','empty'));
}
function pubUpdateStreamers(){
 const select=by('publisherStreamer'),previous=select.value;
 const names=[...new Set(pubRows.map(r=>r.source_name).filter(Boolean))].sort((a,b)=>a.localeCompare(b,'pt-BR'));
 const all=el('option','Todos os streamers');all.value='';select.replaceChildren(all);
 for(const name of names){const option=el('option',name);option.value=name;select.append(option)}
 if(names.includes(previous))select.value=previous;
}
async function pubApi(path,method='GET',data){
 const r=await fetch(path,{method,credentials:'same-origin',headers:{'Content-Type':'application/json','X-CortaLive-Publisher':'1'},body:data===undefined?undefined:JSON.stringify(data)});
 const out=await r.json().catch(()=>({error:'Resposta inválida'}));
 if(!r.ok)throw new Error(out.error||'Publisher indisponível');return out;
}
function closePublisherReview(){pubReviewVersion++;const root=by('publisherReview');root?.replaceChildren();root?.classList.add('hidden')}
function forgetDeletedCut(id){
 justRemovedCuts.add(id);extraClipRows.delete(id);selectedCuts.delete(id);pubThumbs.delete(id);
}
async function deleteLocalClip(id,sent=false){
 if(!await appConfirm(sent?'Excluir do celular?':'Excluir clipe?',sent?'O clipe ficará na lixeira por duas horas. O vídeo no TikTok será mantido.':'O clipe ficará na lixeira por duas horas e poderá ser restaurado. Vídeos já publicados no TikTok serão mantidos.','Excluir',true,'trash'))return false;
 try{
  const deletion=await api('/api/clips/'+encodeURIComponent(id)+'/delete','POST',{});
  if(deletion.ok!==true)throw new Error(deletion.error||'Exclusão não confirmada');
  forgetDeletedCut(id);
  if(st.currentClip?.id===id){closeClipPlayer();st.currentClip=null;}
  refreshClipBatch();
  let managedCopiesRemoved=deletion.managed_gallery_copy_removed!==false;
  try{if(window.CortaLiveAndroid?.deleteManagedCopies){const androidRemoved=window.CortaLiveAndroid.deleteManagedCopies(id)!==false;managedCopiesRemoved=managedCopiesRemoved&&androidRemoved}}catch(e){managedCopiesRemoved=false}
  pubThumbs.delete(id);pubRows=pubRows.filter(r=>r.id!==id);pubSignature='';st.clipFingerprint='';
  if(['publisher','sent'].includes(st.tab)){closePublisherReview();pubRenderRows();void loadPublisher()}
  void Promise.resolve().then(refresh).catch(()=>{});const remotePending=deletion.remote_delete_state!=='DONE';const copyMessage=managedCopiesRemoved?'Cópias sem registro não foram alteradas.':'Uma cópia gerenciada foi preservada; confirme a autorização do Android para removê-la.';if(deletion.trash_expires){notify('Clipe na lixeira por 2 horas.');if(by('clipTrashPanel')?.open)void loadClipTrash()}else notify((remotePending?'Arquivo local excluído; exclusão na VPS pendente de sincronização. ':'Exclusão local e remota concluída. ')+copyMessage);return true;
 }catch(e){notify(e.message,true);return false}
}
function pubSetPauseState(paused){
 pubPaused=typeof paused==='boolean'?paused:null;
 const control=by('publisherPause');
 actionLabel(control,pubPaused?'play':'pause',pubPaused?'Retomar envios':'Pausar envios');
 control.dataset.paused=String(pubPaused);
 control.disabled=pubPauseBusy||pubPaused===null;
 by('publisherNotice').textContent=pubPaused===null?'Estado dos envios indisponível':pubPaused?'Envios pausados':'Envios habilitados';
}
function pubSetMinimum(value,editable=true){
 const input=by('publisherMinScore'),button=by('publisherMinSave');
 const next=Number.isInteger(value)&&value>=0&&value<=100?value:null;
 if(pubMinScore!==next||input.value==='')input.value=next===null?'':String(next);
 pubMinScore=next;input.disabled=!editable||next===null||pubMinBusy;
 button.disabled=input.disabled||Number(input.value)===next;
 by('publisherMinStatus').textContent=next===null?'Nota mínima indisponível.':'Atual: acima de '+next+' pontos. Avaliações incertas continuam bloqueadas.';
}
function renderPublisherQuality(quality,minimum,status,time){
 const box=by('publisherQuality'),checked=quality.eligible+quality.low+quality.uncertain,total=checked+quality.pending;
 const summary=el('span',checked+' de '+total+' avaliados','publisher-quality-summary');
 const grid=el('span',null,'publisher-quality-grid');
 for(const [value,label] of [[quality.pending,'Aguardando nota'],[quality.eligible,'Acima de '+minimum],[quality.low,'Até '+minimum],[quality.uncertain,'Avaliações incertas']]){
  const cell=el('span',null,'publisher-quality-cell');cell.append(el('strong',String(value)),el('small',label));grid.append(cell);
 }
 const footer=el('span',(quality.eligible===0?'Nenhum corte liberado ainda. ':'')+'Atualizado '+time+' · '+status,'publisher-quality-footer');
 box.replaceChildren(summary,grid,footer);
}
function markPublisherQualityStale(){
 const box=by('publisherQuality');
 if(!box.querySelector('.publisher-quality-stale'))box.append(el('span','Aguardando nova consulta.','publisher-quality-stale'));
}
async function loadPublisher(){
 if(pubLoading)return;pubLoading=true;
 const epoch=pubPauseEpoch,minEpoch=pubMinEpoch;
 try{
  const d=await pubApi('/api/publisher/status');
  if(minEpoch!==pubMinEpoch)return;
  if(!pubMinBusy)pubSetMinimum(d.minimum_score,d.editable_minimum_score===true);
  if(epoch===pubPauseEpoch&&!pubPauseBusy)pubSetPauseState(d.paused);
  const c=d.eligible_counts||d.counts||{};
  publisherMetrics(c);
  pubRows=Array.isArray(d.clips)?d.clips:[];
  const quality=pubQualityCounts(pubRows);
  renderPublisherQuality(quality,pubMinScore??85,PUB_SERVICE[d.context_service]||'Estado da análise indisponível',new Date().toLocaleTimeString('pt-BR',{hour:'2-digit',minute:'2-digit',second:'2-digit'}));
  pubUpdateStreamers();pubRenderRows();
 }catch(e){
  if(!pubMinBusy)pubSetMinimum(null,false);
  if(epoch===pubPauseEpoch&&!pubPauseBusy){pubSetPauseState(null);by('publisherNotice').textContent='Falha na atualização · tentar novamente';}
  markPublisherQualityStale();
 }
 finally{pubLoading=false}
}
async function openPublisherBatch(liveId, candidates){
 // Freeze only the specific previewed rows on entry; later arrivals are never added.
 const members=candidates.filter(r=>r.live_id===liveId&&pubCanSchedule(r)&&/^[a-f0-9]{64}$/.test(r.review_digest||'')).slice(0,100).map(r=>({...r}));
 if(!members.length){notify('Nenhum corte pronto para revisar nesta live.',true);return}
 closePublisherReview();const version=pubReviewVersion,root=by('publisherReview');
 root.classList.remove('hidden');root.append(el('p','Consultando a conta do TikTok…'));
 try{
  const opts=await pubApi('/api/publisher/options');
  if(version!==pubReviewVersion||st.tab!=='publisher')return;
  if(!opts.can_post||!opts.noncommercial||opts.public_only_direct!==true||opts.privacy?.length!==1||opts.privacy[0]!=='PUBLIC_TO_EVERYONE')throw new Error('A publicação pública exclusiva não está disponível. Revise os clipes individualmente.');
  root.replaceChildren(el('h3','Revisar live de '+(members[0].source_name||'Streamer')),el('p','@'+opts.username+' · Público · '+members.length+' cortes disponíveis'));
  root.append(el('small','Confira a prévia de cada vídeo, ajuste as descrições se precisar e desmarque os cortes que não deseja publicar agora. Novos cortes não entram neste lote.','help'));
  const entries=[];
  for(const [index,row] of members.entries()){
   const card=el('article',null,'cloud-panel publisher-card');card.style.cssText='padding:12px;display:grid;gap:8px';
   const valid=Number(row.duration)<=Number(opts.duration_max);
   const include=el('input');include.type='checkbox';include.checked=valid;include.disabled=!valid;
   const choice=el('label');choice.append(include,document.createTextNode(' Incluir corte '+(index+1)+' · '+Math.round(row.duration)+'s'));card.append(choice);
   if(!valid)card.append(el('small','Duração indisponível para publicar.','error'));
   const video=el('video');video.controls=true;video.playsInline=true;video.preload='none';video.style.cssText='width:100%;max-height:48vh;background:#090d12;';video.src='/api/clips/'+encodeURIComponent(row.id)+'/video';if(pubThumbs.has(row.id))video.poster=pubThumbs.get(row.id);card.append(video);
   const caption=el('textarea');caption.value=row.series_title?row.caption:(['missing','transcript_only'].includes(row.context)?(row.fallback_caption||''):row.caption);caption.value=caption.value||row.fallback_caption||'';caption.maxLength=2200;caption.rows=3;caption.style.cssText='width:100%;box-sizing:border-box;font:inherit;padding:10px;border-radius:10px';
   const cap=el('label','Descrição e hashtags');cap.append(caption);card.append(cap);
   if(row.analysis_state==='MANUAL'||row.context==='transcript_only')card.append(el('small','Sugestão provisória: confira o contexto antes de autorizar.','help'));
   root.append(card);entries.push({row,include,caption});
  }
  const interactions={};
  for(const [key,label] of [['allow_comment','Permitir comentários'],['allow_duet','Permitir duetos'],['allow_stitch','Permitir costuras']]){
   const input=el('input');input.type='checkbox';input.disabled=opts.interactions?.[key]!==true;
   const wrapper=el('label');wrapper.append(input,document.createTextNode(' '+label));root.append(wrapper);interactions[key]=input;
  }
  root.append(el('p','Os vídeos selecionados serão enviados para publicação pública pelo Zernio, com intervalo mínimo de 20 minutos e até 15 envios por dia, em ordem decrescente de nota (somente acima da nota mínima configurada). Um lote grande pode levar vários dias. Esta autorização vale por até 8 dias somente para os vídeos selecionados; o arquivo pode permanecer hospedado no serviço.','help'));
  const terms=el('a','Política de compartilhamento musical do TikTok');terms.href='https://www.tiktok.com/legal/page/global/music-usage-confirmation/en';terms.target='_blank';terms.rel='noopener noreferrer';root.append(terms);
  const declaration=el('small','Ao autorizar, confirmo que revisei cada vídeo selecionado, tenho os direitos de imagem, áudio e conteúdo, nenhum contém publicidade ou promoção comercial, aceito a política musical do TikTok e consinto expressamente no envio público de cada vídeo selecionado, durante os próximos 8 dias.','help');root.append(declaration);
  const submit=btn('Autorizar cortes como Público','primary',async()=>{
   if(version!==pubReviewVersion)return;
   const chosen=entries.filter(e=>e.include.checked&&!e.include.disabled);
   if(!chosen.length){notify('Selecione pelo menos um corte que revisou.',true);return}
   if(chosen.some(e=>!e.caption.value.trim()||e.caption.value.length>2200)){notify('Confira a descrição de cada corte selecionado.',true);return}
   submit.disabled=true;
   try{
    const result=await pubApi('/api/publisher/enqueue-batch','POST',{account:opts.account,live_id:liveId,items:chosen.map(e=>({id:e.row.id,review_digest:e.row.review_digest,caption:e.caption.value})),privacy:'PUBLIC_TO_EVERYONE',public_only_direct:true,reviewed:true,rights:true,consent:true,noncommercial:true,music_confirmed:true,...Object.fromEntries(Object.entries(interactions).map(([k,v])=>[k,v.checked]))});
    closePublisherReview();notify(result.queued+' cortes autorizados. O sistema enviará o lote automaticamente.');await loadPublisher();
   }catch(e){notify(e.message,true);submit.disabled=false}
  });
  function updateCount(){const total=entries.filter(e=>e.include.checked&&!e.include.disabled).length;submit.textContent='Autorizar '+total+(total===1?' corte':' cortes')+' como Público';submit.disabled=total===0}
  for(const e of entries)e.include.addEventListener('change',updateCount);updateCount();
  root.append(submit,btn('Cancelar','btn',closePublisherReview));root.scrollIntoView({block:'start'});
 }catch(e){if(version===pubReviewVersion)root.replaceChildren(el('p',e.message),btn('Fechar','btn',closePublisherReview))}
}
async function openPublisherReview(row){
 if(!pubScoreEligible(row)){notify('Somente cortes com avaliação confirmada acima da nota mínima podem ser publicados.',true);return;}
 if(!pubCanSchedule(row)){notify('Aguarde a análise do áudio terminar.',true);return;}
 closePublisherReview();const version=pubReviewVersion,root=by('publisherReview');
 root.classList.remove('hidden');root.append(el('p','Consultando as permissões do TikTok…'));
 try{
  const opts=await pubApi('/api/publisher/options');
  if(version!==pubReviewVersion||st.tab!=='publisher')return;
  if(!opts.can_post||!opts.noncommercial||!opts.privacy?.length||row.duration>Number(opts.duration_max))throw new Error('Conta ou vídeo indisponível para publicação.');
  root.replaceChildren(el('h3','Revisar vídeo · @'+opts.username));
  const video=el('video');video.controls=true;video.playsInline=true;video.preload='metadata';video.style.width='100%';video.style.maxHeight='55vh';if(pubThumbs.has(row.id))video.poster=pubThumbs.get(row.id);video.src='/api/clips/'+encodeURIComponent(row.id)+'/video';root.append(video);
  if(!pubThumbs.has(row.id))pubGetThumbnail(row.id).then(url=>{if(version===pubReviewVersion&&video.isConnected&&video.paused)video.poster=url}).catch(()=>{});
  const caption=el('textarea');caption.value=row.series_title?row.caption:(['missing','transcript_only'].includes(row.context)?(row.fallback_caption||''):row.caption);caption.placeholder='Descreva o momento real e adicione hashtags relacionadas';caption.maxLength=2200;caption.rows=3;caption.style.cssText='width:100%;box-sizing:border-box;font:inherit;padding:10px;border-radius:10px';const captionLabel=el('label','Descrição da publicação');captionLabel.style.display='block';captionLabel.append(caption);root.append(captionLabel);
  const ga=row.gemini_analysis?.result;if(ga){const panel=el('details',null,'gemini-result');panel.append(el('summary','Sugestões Gemini · confira antes de usar'));panel.append(el('p',`Qualidade ${ga.quality_score}/100 · engajamento ${ga.engagement_score}/100 · ${ga.category||'categoria não informada'}`,'help'));if(row.gemini_review_required)panel.append(el('strong','Revisão manual obrigatória: a análise Gemini não passou no gate de qualidade/evidência.','help'));panel.append(el('p',ga.summary||'Resumo indisponível.','help'));panel.append(el('small',`Trecho sugerido ${Number(ga.start_seconds||0).toFixed(1)}s–${Number(ga.end_seconds||0).toFixed(1)}s · streamer/conteúdo reagido: ${ga.speaker_distinction==='uncertain'?'incerto':'discernível'}${ga.cut_incomplete?' · corte possivelmente incompleto':''}`,'help'));if(Array.isArray(ga.evidence))for(const item of ga.evidence)panel.append(el('small',`${Number(item.start_seconds||0).toFixed(1)}s–${Number(item.end_seconds||0).toFixed(1)}s · ${item.text} · confiança ${Math.round(Number(item.confidence||0)*100)}%`,'help'));for(let i=0;i<ga.titles.length;i++){const choice=btn((i===ga.best_title_index?'★ ':'')+ga.titles[i],'btn',()=>{caption.value=ga.titles[i]+'\n'+ga.caption+'\n'+ga.hashtags.join(' ');caption.dispatchEvent(new Event('input',{bubbles:true}));notify('Sugestão inserida. Confira e edite antes de autorizar.')});panel.append(choice)}for(const candidate of row.continuity_suggestions||[]){panel.append(btn('Vincular à sequência: '+(candidate.title||candidate.id),'btn',async()=>{try{await pubApi('/api/publisher/'+encodeURIComponent(row.id)+'/sequence','POST',{candidate_id:candidate.id,accept:true});notify('Vínculo salvo com evidência.');await loadPublisher()}catch(e){notify(e.message,true)}}))}panel.append(el('small','A análise não aprova nem publica o vídeo. Evidências e tempos são sugestões para revisão.','help'));root.append(panel)}
  const gaState=row.gemini_analysis;if(gaState?.state==='FAILED'){const status=el('section',null,'gemini-result');status.append(el('strong','Análise Gemini não concluída','help'),el('p',gaState.message||'Falha Gemini sem descrição disponível.','help'));if(gaState.can_retry){let retryButton;retryButton=btn('Agendar nova tentativa segura','btn',async()=>{retryButton.disabled=true;try{const result=await pubApi('/api/publisher/'+encodeURIComponent(row.id)+'/gemini/retry','POST',{});notify(result.message||'Nova tentativa agendada.');retryButton.textContent='Tentativa agendada';await loadPublisher()}catch(e){notify(e.message,true);retryButton.disabled=false}});status.append(retryButton)}root.append(status)}else if(gaState?.state==='RETRY_WAIT'){root.append(el('p','Nova tentativa Gemini aguardando o intervalo de segurança.','help'))}
  if(row.context==='missing'){
   const info=el('small',pubAnalysisLabel(row)+'. O título provisório pode ser editado ou substituído pela análise.','help');
   root.append(info);
   const refresh=btn('Buscar descrição atualizada','btn',async()=>{
    refresh.disabled=true;
    try{
     const data=await pubApi('/api/publisher/status');
     if(version!==pubReviewVersion)return;
     const latest=(data.clips||[]).find(x=>x.id===row.id);
     if(!latest||!['REVIEW','READY'].includes(latest.state)){notify('O estado do clipe mudou. Reabra a revisão.',true);return}
     if(latest.context==='missing'){info.textContent=pubAnalysisLabel(latest);return}
     if(latest.context==='transcript_only'){info.textContent='Áudio transcrito, mas sem sugestão curta confiável. Confira a fala abaixo.';if(latest.excerpt){const details=el('details');details.open=true;details.append(el('summary','Trecho reconhecido automaticamente'),el('p',latest.excerpt,'help'));info.after(details)}refresh.remove();return}
     if(caption.value.trim()&&!await appConfirm('Substituir descrição?','O texto que você escreveu será substituído pela nova sugestão.','Substituir',false,'edit'))return;
     caption.value=latest.caption;info.textContent='Sugestão atualizada. Confira o vídeo antes de aprovar.';
     if(latest.excerpt){const details=el('details');details.append(el('summary','Ver trecho da transcrição'),el('p',latest.excerpt,'help'));info.after(details)}
     refresh.remove();
    }catch(e){notify(e.message,true)}finally{refresh.disabled=false}
   });root.append(refresh);
  }
  else if(row.context==='local_ai'){root.append(studioHelp('IA local','Sugestão gerada no celular e conferida com o texto transcrito. Confira o vídeo antes de autorizar.'));}
  else if(row.context==='visual'){root.append(studioHelp('Texto reconhecido nas imagens','Sugestão baseada em texto visível no vídeo. Confira antes de autorizar.\n\n'+(row.excerpt||'')));}
  else if(['conservative','short_speech'].includes(row.context)){
   root.append(studioHelp('Sobre a sugestão e a transcrição','Sugestão baseada na fala. Confira o sentido no vídeo antes de aprovar.\n\n'+(row.excerpt||'')));
  }
  else if(['transcript','transcript_only'].includes(row.context)){
   root.append(el('small',row.context==='transcript_only'?'Sugestão provisória: confirme ou edite após conferir o vídeo.':'Trecho curto da transcrição automática. Confirme a fala antes de publicar.','help'));
   if(row.excerpt)root.append(studioHelp('Trecho reconhecido automaticamente',row.excerpt));
  }
  else if(row.context==='title')root.append(el('small','Sugestão baseada no título existente. Confirme o contexto no vídeo.','help'));
  root.append(btn('Copiar descrição e hashtags','btn',()=>pubCopyCaption(caption.value)));
  const mode=el('select');for(const [value,label] of [['direct','Publicação automática direta'],['draft','Rascunho assistido no TikTok']]){const item=el('option',label);item.value=value;mode.append(item)}
  const modeLabel=el('label','Modo de publicação');modeLabel.style.display='block';mode.style.cssText='display:block;width:100%;font:inherit;padding:10px;margin-top:4px;border-radius:10px';modeLabel.append(mode);root.append(modeLabel);
  const modeHelp=el('small','O vídeo será publicado pelo Zernio quando chegar a vez na fila.','help');root.append(modeHelp);
  const privacy=el('select');const placeholder=el('option','Selecione a privacidade');placeholder.value='';privacy.append(placeholder);
  for(const level of opts.privacy){const option=el('option',({PUBLIC_TO_EVERYONE:'Público',MUTUAL_FOLLOW_FRIENDS:'Amigos',FOLLOWER_OF_CREATOR:'Seguidores',SELF_ONLY:'Somente eu'})[level]||level);option.value=level;privacy.append(option)}
  const privacyLabel=el('label','Visibilidade');privacyLabel.style.display='block';privacy.style.cssText='display:block;width:100%;font:inherit;padding:10px;margin-top:4px;border-radius:10px';privacyLabel.append(privacy);root.append(privacyLabel);
  const fixedPublicNotice=el('p','Visibilidade: Público · única opção disponível nesta conexão do TikTok.','help');root.append(fixedPublicNotice);
  const fixedPublic=()=>mode.value==='direct'&&opts.public_only_direct===true&&opts.privacy.length===1&&opts.privacy[0]==='PUBLIC_TO_EVERYONE';
  function check(label,enabled=true){const input=el('input');input.type='checkbox';input.disabled=!enabled;const wrapper=el('label');wrapper.style.display='block';wrapper.append(input,document.createTextNode(' '+label));root.append(wrapper);return input}
  const interactions={};
  for(const [key,label] of [['allow_comment','Permitir comentários'],['allow_duet','Permitir duetos'],['allow_stitch','Permitir costuras']])interactions[key]=check(label,opts.interactions[key]===true);
  const enabledInteractions=Object.values(interactions).filter(v=>!v.disabled);
  const allInteractions=btn('Permitir todas as interações disponíveis','btn',()=>{
   for(const input of enabledInteractions)input.checked=true;
  });
  allInteractions.disabled=!enabledInteractions.length;
  root.append(allInteractions);
  root.append(studioHelp('Sobre hospedagem e envio','Envio pelo Zernio em segundo plano. O vídeo poderá permanecer hospedado no serviço e levar alguns minutos para aparecer no TikTok.'));
  const terms=el('a','Política de compartilhamento musical do TikTok');terms.href='https://www.tiktok.com/legal/page/global/music-usage-confirmation/en';terms.target='_blank';terms.rel='noopener noreferrer';root.append(terms);
  const declaration=el('small','Ao tocar em Autorizar e agendar, confirmo que revisei o vídeo inteiro, possuo os direitos sobre imagem, áudio e conteúdo, que o vídeo não é publicidade nem promoção comercial, aceito a política musical do TikTok e autorizo o envio deste vídeo pelo Zernio.','help');
  root.append(declaration);
  const submit=btn('Autorizar e agendar','primary',async()=>{
   if(!caption.value.trim()){notify('Escreva a descrição do vídeo.',true);caption.focus();return}
   const isFixedPublic=fixedPublic(), selectedPrivacy=isFixedPublic?'PUBLIC_TO_EVERYONE':privacy.value;
   if(!selectedPrivacy){notify('Escolha a visibilidade.',true);privacy.focus();return}
   submit.disabled=true;
   try{
    // The explicitly labelled publish button is the user's per-video confirmation.
    const confirmed=true;
    await pubApi('/api/publisher/'+encodeURIComponent(row.id)+'/enqueue','POST',{account:opts.account,caption:caption.value,delivery_mode:mode.value,privacy:selectedPrivacy,public_only_direct:isFixedPublic,reviewed:confirmed,rights:confirmed,noncommercial:confirmed,music_confirmed:confirmed,consent:confirmed,...Object.fromEntries(Object.entries(interactions).map(([k,v])=>[k,v.checked]))});
    const draft=mode.value==='draft';closePublisherReview();notify(draft?'Rascunho autorizado e colocado na fila. A descrição fica disponível para copiar.':'Vídeo autorizado. Envio em fila, com intervalo mínimo de 20 minutos.');await loadPublisher()
   }catch(e){notify(e.message,true);submit.disabled=false}
  });
  function updatePublicationMode(){const draft=mode.value==='draft',fixed=fixedPublic();privacyLabel.style.display=fixed?'none':'block';fixedPublicNotice.style.display=fixed?'block':'none';privacy.value='';submit.textContent=draft?'Autorizar envio do rascunho':fixed?'Autorizar e agendar como Público':'Autorizar e agendar';modeHelp.textContent=draft?'O vídeo será enviado à caixa de entrada. Copie a descrição pronta e escolha a visibilidade e interações finais no TikTok.':fixed?'O vídeo será publicado como Público pelo Zernio quando chegar a vez na fila.':'O vídeo será publicado pelo Zernio quando chegar a vez na fila.';declaration.textContent='Ao tocar em '+submit.textContent+', confirmo que revisei o vídeo inteiro, possuo os direitos de imagem, áudio e conteúdo, que não é publicidade nem promoção comercial, aceito a política musical e autorizo este envio pelo Zernio.';}
  mode.addEventListener('change',updatePublicationMode);updatePublicationMode();
  root.append(submit,btn('Cancelar','btn',closePublisherReview));root.scrollIntoView({block:'start'});
 }catch(e){if(version===pubReviewVersion)root.replaceChildren(el('p',e.message),btn('Fechar','btn',closePublisherReview))}
}
by('publisherFilter').addEventListener('change',pubRenderRows);
by('publisherStreamer').addEventListener('change',pubRenderRows);
by('publisherMinScore').addEventListener('input',()=>{
 const value=by('publisherMinScore').valueAsNumber;
 by('publisherMinSave').disabled=pubMinBusy||pubMinScore===null||!Number.isInteger(value)||value<0||value>100||value===pubMinScore;
});
by('publisherMinSave').addEventListener('click',async()=>{
 const value=by('publisherMinScore').valueAsNumber;
 if(pubMinBusy||pubMinScore===null||!Number.isInteger(value)||value<0||value>100||value===pubMinScore)return;
 pubMinBusy=true;by('publisherMinSave').disabled=true;by('publisherMinScore').disabled=true;
 try{
  const result=await pubApi('/api/publisher/minimum-score','POST',{minimum_score:value});
  if(result.minimum_score!==value)throw new Error('Nota mínima não confirmada.');
  pubMinEpoch++;pubSetMinimum(value);closePublisherReview();pubRows=[];pubSignature='';pubRenderRows();
  notify('Nota mínima salva: acima de '+value+' pontos.');
 }catch(e){notify(e.message,true)}
 finally{pubMinBusy=false;pubSetMinimum(pubMinScore);void loadPublisher();setTimeout(loadPublisher,1000)}
});
by('publisherRefresh').addEventListener('click',loadPublisher);
by('sentRefresh').addEventListener('click',loadPublisher);
by('publisherPause').addEventListener('click',async()=>{
 if(pubPaused===null||pubPauseBusy)return;const desired=!pubPaused;
 pubPauseBusy=true;by('publisherPause').disabled=true;
 try{
  if(!desired&&!await appConfirm('Retomar envios?','Os vídeos já aprovados voltarão a ser enviados conforme a fila e as autorizações existentes.','Retomar',false,'send'))return;
  pubPauseEpoch++;
  const result=await pubApi('/api/publisher/pause','POST',{paused:desired});
  if(result.paused!==desired)throw new Error('Estado não confirmado; atualize a fila.');
  pubSetPauseState(result.paused);notify(desired?'Envios pausados. Fila preservada.':'Envios aprovados retomados.');
 }catch(e){pubSetPauseState(null);notify(e.message,true)}
 finally{pubPauseBusy=false;by('publisherPause').disabled=pubPaused===null;void loadPublisher()}
});
setInterval(()=>{if(st.authed&&['publisher','sent'].includes(st.tab)&&by('publisherReview').classList.contains('hidden'))loadPublisher()},15000);

let savedTab='monitor';try{const candidate=sessionStorage.getItem('cortalive.activeTab');if(TAB_NAMES.includes(candidate))savedTab=candidate}catch(e){}tab(savedTab);
function canMark(j){return ['CAPTURING','ANALYZING','RENDERING'].includes(j.state)&&Number(j.seconds)>3}
async function mark(j){try{const r=await api('/api/jobs/'+j.id+'/mark','POST',{note:'Momento escolhido pelo usuário'});notify('★ Marcação salva! 45s antes + 45s depois; até 2min30s se continuar.');await refresh()}catch(e){notify(e.message,true)}}
function compactName(url){try{const u=new URL(url);return u.hostname.replace('www.','')+' / '+decodeURIComponent(u.pathname.slice(1,25))}catch(e){return url}}
function jobIdentity(job){
 let name=job.display_name||job.streamer_name||job.channel_name||'',isVod=false;
 try{
  const url=new URL(job.url),segments=url.pathname.split('/').filter(Boolean).map(part=>{try{return decodeURIComponent(part)}catch(e){return part}});
  const videoIndex=segments.findIndex(part=>['videos','video','vods','replay'].includes(part.toLowerCase()));
  isVod=videoIndex>=0||['watch','video'].includes(segments[0]?.toLowerCase())||job.is_live===false;
  if(!name){const userSegment=videoIndex>0?segments[videoIndex-1]:segments.find(part=>!['watch','live','embed','videos','video','vods','replay'].includes(part.toLowerCase()));name=userSegment||url.hostname.replace(/^www\./,'')}
  const platform=({kick:'Kick',twitch:'Twitch',youtube:'YouTube',tiktok:'TikTok'})[job.platform]||job.platform||url.hostname.replace(/^www\./,'');
  const explicit=String(job.media_type||job.stream_type||job.content_type||job.type||'').toLowerCase();
  if(!isVod&&/\b(vod|video|replay)\b/.test(explicit))isVod=true;
  return {name,platform,kind:isVod?'VOD':'Live'};
 }catch(e){return {name:name||String(job.url||'Origem não identificada'),platform:job.platform||'',kind:isVod?'VOD':'Live'}}
}
async function cancelManualRender(taskId,button){if(!taskId)return;if(button)button.disabled=true;try{const result=await api('/api/marks/'+taskId+'/cancel','POST',{});notify(result.state==='cancelling'?'Cancelando somente esta marcação…':'Marcação cancelada.');await refresh()}catch(e){notify(e.message,true);await refresh()}finally{if(button)button.disabled=false}}
function addRenderCancel(parent,task){if(task?.kind!=='manual'||task.cancelable!==true||!task.task_id)return;parent.append(btn('Cancelar edição','btn danger render-cancel',e=>cancelManualRender(task.task_id,e.currentTarget)))}
function scoreControl(kind,item){
 const current=Number.isInteger(item.min_score)?item.min_score:86;
 const button=actionButton('target','Nota: '+current+' pts','btn',async()=>{
  const raw=await appScore(current);
  if(raw===null)return;
  if(!Number.isInteger(raw)||raw<0||raw>100)return;
  button.disabled=true;
  try{await api('/api/'+kind+'/'+item.id+'/min-score','POST',{min_score:Number(raw)});st.jobFingerprint='';if(by('channels'))by('channels').dataset.signature='';await refresh();notify('Nota atualizada para os próximos cortes.');}
  catch(e){notify(e.message,true)}finally{button.disabled=false}
 });return button;
}
function captureVisible(c){return st.showOldClips||c.delivery_origin==='vps'||c.capture_accepted===1||c.capture_accepted===true||Number(c.score)>85}
function liveCycleText(summary){
 const b=summary?.current;
 if(!b||!Number.isFinite(b.number)||!Number.isFinite(b.elapsed_seconds)||b.number<1)return '';
 const min=Number(summary.target_seconds)||1800,max=Number(summary.max_seconds)||2400;
 const elapsed=fmt(Math.max(0,Math.min(max,b.elapsed_seconds)));
 if(b.phase==='extending')return 'Bloco '+b.number+' · '+elapsed+' / '+Math.round(max/60)+' min · estendido';
 if(b.phase==='finished')return 'Último bloco · '+elapsed;
 if(b.phase!=='recording')return '';
 return 'Bloco '+b.number+' · '+elapsed+' / '+Math.round(min/60)+' min'+(b.carry_in?' · continuação':'');
}
function vpsDeliveryLine(info,delivery){
 const saved=info?.last_result?.state==='saved';
 const target=typeof delivery?.clip_id==='string'&&/^[a-f0-9]{32}$/.test(delivery.clip_id);
 const wait='Salvo na VPS · Aguardando chegar em Cortes';
 const context=saved&&delivery?.clip_id===info.last_result.clip_id?wait:'Recebendo corte da fila';
 if(target){
  const received=delivery.received_bytes, total=delivery.expected_bytes;
  if(delivery.state==='receiving'&&Number.isSafeInteger(received)&&Number.isSafeInteger(total)&&received>0&&received<total){
   const left=Math.ceil(100*(total-received)/total);
   return {text:context+' · '+left+'% restante',received,total};
  }
  if(delivery.state==='verifying')return {text:'100% baixado · Verificando para aparecer em Cortes'};
  if(delivery.state==='paused')return {text:'Entrega pausada · Aguardando dados da VPS'};
  if(delivery.state==='retrying')return {text:'Entrega interrompida · Aguardando nova tentativa'};
  if(delivery.state==='starting')return {text:context+' · Iniciando transferência'};
 }
 if(saved&&delivery?.last_saved_here===true)return {text:'✓ 100% · Clipe confirmado em Cortes'};
 if(saved)return {text:wait};
 return null;
}
function addVpsDelivery(panel,line){
 panel.append(el('div',line.text,'render-progress-row'));
 if(line.total){
  const meter=el('progress');
  meter.setAttribute('max',String(line.total));meter.setAttribute('value',String(line.received));
  meter.setAttribute('aria-label','Progresso da entrega do corte no celular');
  meter.setAttribute('style','display:block;width:100%;margin-top:4px');
  panel.append(meter);
 }
}
/* STORY_UI_BEGIN */
function vpsStoryUi(data,memo,now) {
 const info=data?.render, current=info?.current||{}, last=info?.last_result||{};
 if(!info||data.engine_online===false){memo.id=null;return null;}
 const story=k=>k==='storyauto'||k==='storymanual';
 const candidate=story(current.kind)?current:(info.tasks||[]).find(x=>story(x?.kind));
 const stillLive=id=>(data.jobs||[]).some(j=>j?.id===id&&['CAPTURING','RECONNECTING','CONNECTING','ANALYZING','RENDERING','PAUSING','QUEUED'].includes(j.state));
 const terminal=id=>last.job_id===id&&Number.isFinite(last.at)&&last.at*1000>=memo.started-1000&&['saved','failed','cancelled','skipped','interrupted'].includes(last.state);
 if(candidate?.job_id) {
  const id=candidate.job_id;
  if(memo.id!==id||now-memo.seen>62000||terminal(id)){memo.id=id;memo.started=now;memo.phase='analyzing';}
  memo.seen=now;
  if(current.cancel_requested&&story(current.kind)){memo.id=null;return {text:'Cancelando…'};}
  if(story(current.kind)&&/^(Unindo blocos|Extraindo áudio|Analisando enquadramento|Codificando vídeo|Verificando qualidade|Salvando clipe)/i.test(current.note||''))memo.phase='rendering';
  return {text:memo.phase==='rendering'?'Gerando o vídeo final':'Analisando a live · Aguardando desfecho'};
 }
 if(!memo.id||!stillLive(memo.id)||terminal(memo.id)||now-memo.seen>62000){memo.id=null;return null;}
 if(current.kind)return null;
 return {text:memo.phase==='rendering'?'Aguardando confirmação do vídeo':'Analisando a live · Aguardando desfecho'};
}
/* STORY_UI_END */
const vpsStoryProgressMemo={};


/* MEASURED_STAGE_BEGIN */
function verifiedStoryMeter(data,now){
 const r=data?.render||{},m=r.story_progress;
 if(data?.engine_online===false||!m||!Number.isFinite(m.updated_at)||now-m.updated_at*1000>24000||m.updated_at*1000>now+5000)return null;
 const job=r.current?.job_id;
 if((job&&job!==m.job_id)||!Array.isArray(data.jobs)||!data.jobs.some(j=>j?.id===m.job_id))return null;
 const int=v=>Number.isSafeInteger(v)&&v>=0;
 if(m.stage==='analyzing'){
  if(!int(m.analyzed_seconds)||!int(m.available_seconds)||m.available_seconds<=0||m.analyzed_seconds>m.available_seconds)return null;
  const percent=m.percent===100&&m.available_seconds===m.analyzed_seconds?100:
     Math.min(99,Math.floor(100*m.analyzed_seconds/m.available_seconds));
  return {percent,text:'Análise · '+percent+'% do trecho capturado até agora',aria:'Trecho capturado já analisado'};
 }
 if(!['editing','packaging','waiting_render'].includes(m.stage)||!int(m.parts_done)||!int(m.parts_total)||!int(m.completed_seconds)||!int(m.total_seconds)
    ||m.parts_total<1||m.parts_done>m.parts_total||m.total_seconds<1||m.completed_seconds>m.total_seconds)return null;
 if(m.stage==='packaging'&&m.parts_done===m.parts_total&&m.completed_seconds===m.total_seconds)
  return {percent:100,text:'Partes editadas · 100% · Juntando e verificando o vídeo final',aria:'Partes do corte editadas'};
 const percent=Math.min(99,Math.floor(100*m.completed_seconds/m.total_seconds));
 if(m.stage==='waiting_render'&&m.parts_done===0&&percent===0)
  return {percent:0,text:'Edição · 0% · Desfecho confirmado, aguardando edição',aria:'Partes do corte editadas'};
 return {percent,text:'Edição · '+percent+'% do vídeo · '+m.parts_done+' de '+m.parts_total+' partes concluídas',aria:'Partes do corte editadas'};
}
/* MEASURED_STAGE_END */
function addVerifiedStoryMeter(panel,line){
 panel.append(el('div',line.text,'render-progress-row'));
 const meter=el('progress');
 meter.setAttribute('max','100');meter.setAttribute('value',String(line.percent));meter.setAttribute('aria-label',line.aria);
 meter.setAttribute('style','display:block;width:100%;margin-top:4px');panel.append(meter);
}

/* PIPELINE20_BEGIN */
function verifiedPipelineAlert(data,now){
 const report=data?.render?.monitoring_health;
 if(data?.engine_online===false||!report||!Number.isFinite(report.at)||
    now-report.at*1000>300000||report.at*1000>now+5000||!Array.isArray(report.jobs))return null;
 const jobs=Array.isArray(data.jobs)?data.jobs:[];
 const items=report.jobs.filter(row=>row&&typeof row.id==='string'&&
    jobs.some(j=>j?.id===row.id&&j.state==='CAPTURING')&&Array.isArray(row.attention)&&
    Number.isInteger(row.without_clip_s)&&row.without_clip_s>=0&&row.without_clip_s<864000);
 const failed=items.find(row=>row.attention.includes('sem_corte_20_min')&&row.stage==='candidate_failed');
 const pending=items.find(row=>row.attention.includes('entrega_pendente_20_min'));
 const slow=items.filter(row=>row.attention.includes('sem_corte_20_min')&&row.without_clip_s>=1200)
                 .sort((a,b)=>b.without_clip_s-a.without_clip_s)[0];
 if(!slow&&!pending)return null;
 if(pending)return 'Corte salvo na VPS, mas a entrega ao celular está pendente há 20 min ou mais.';
 const chosen=failed||slow,min=Math.floor(chosen.without_clip_s/60);
 const reason={
  candidate_failed:'A última tentativa não passou na verificação do vídeo.',
  waiting_queue:chosen.attention.includes('sem_avanco_20_min')?'Candidato sem avanço na fila.':'Candidato aguardando a fila.',
  rendering:chosen.attention.includes('sem_avanco_20_min')?'Edição sem avanço.':'Um corte está sendo editado.',
  analyzing:chosen.attention.includes('sem_avanco_20_min')?'Análise sem avanço.':'Há um trecho em análise, sem desfecho confirmado.',
  looking_for_candidate:Number.isFinite(chosen.peak_recent)&&Number.isFinite(chosen.minimum)&&chosen.peak_recent<chosen.minimum?
      'Nenhum trecho recente atingiu a nota mínima.':'Nenhum trecho foi selecionado para edição ainda.'
 }[chosen.stage]||'A VPS continua gravando.';
 return 'Sem corte salvo há '+min+' min. '+reason;
}
/* PIPELINE20_END */

function showVpsRenderProgress(data){
 const info=data?.render,job=info?.current?.kind?info.current:info?.remote?.kind?info.remote:null;
 const storyUi=vpsStoryUi(data,vpsStoryProgressMemo,Date.now());
 const measured=verifiedStoryMeter(data,Date.now());
 const pipelineAlert=verifiedPipelineAlert(data,Date.now());
 const storyPrimary=job&&['storyauto','storymanual'].includes(job.kind);
 for(const id of ['renderProgress','clipRenderProgress']){
  const panel=by(id);if(!panel)continue;
  const delivery=data?.delivery, line=vpsDeliveryLine(info,delivery);
  const sig=JSON.stringify([data?.engine_online,info?.queued,storyPrimary?null:job,info?.last_result,line,storyUi,measured,pipelineAlert]);
  if(panel.renderStatusFingerprint===sig)continue;
  panel.renderStatusFingerprint=sig;
  panel.replaceChildren();
  panel.classList.remove('hidden','queue-quiet');
  if(data?.engine_online===false||!info){
   panel.append(el('strong','VPS sem resposta · progresso e fila indisponíveis.'));
   if(delivery?.state&&line)addVpsDelivery(panel,line);
   continue;
  }
  const queue=Number.isInteger(info.queued)&&info.queued>=0?info.queued+' na fila':'Fila indisponível';
  if(!job&&!storyUi&&!measured&&!pipelineAlert&&info.queued===0&&!info.last_result?.state&&!line){
   panel.classList.add('queue-quiet');panel.append(el('span','VPS · fila vazia'));continue;
  }
  panel.append(el('strong','VPS · '+queue,'render-progress-label'));
  if(pipelineAlert)panel.append(el('div',pipelineAlert,'render-progress-row'));
  if(measured)addVerifiedStoryMeter(panel,measured);
  else if(storyUi)panel.append(el('div',storyUi.text,'render-progress-row'));
  if(job&&!storyPrimary){
   const label=({auto:'Corte automático',manual:'Sua marcação',edit:'Edição',variant:'Versão alternativa'})[job.kind]||'Corte em edição';
   const actual=Number.isFinite(job.progress)&&job.progress>=0&&job.progress<=100?Math.round(job.progress):null;
   const note=job.cancel_requested?'Cancelando…':job.note||'Preparando';
   panel.append(el('div',label+' · '+(actual===null?'':actual+'% · ')+note,'render-progress-row'));
   if(actual!==null){
    const meter=el('progress');
    meter.setAttribute('max','100');meter.setAttribute('value',String(actual));
    meter.setAttribute('aria-label','Progresso do corte na VPS');meter.setAttribute('style','display:block;width:100%;margin-top:4px');
    panel.append(meter);
   }
  }
  if(line)addVpsDelivery(panel,line);
  else if(!job&&['failed','waiting'].includes(info.last_result?.state))panel.append(el('div','Corte anterior: '+(info.last_result.message||'Corte ainda não salvo')));
  else if(!job&&!storyUi&&!measured&&!pipelineAlert)panel.append(el('div','Nenhum corte em edição'));
 }
}
function renderJobs(data){const progress=by('renderProgress');
const onVps=data.execution_origin==='vps';
if(onVps)showVpsRenderProgress(data);
else {
 if(progress)progress.renderStatusFingerprint=null;
 const clipProgress=by('clipRenderProgress');
 if(clipProgress){clipProgress.renderStatusFingerprint=null;clipProgress.classList.add('hidden')}
}
if(progress&&!onVps){
 const onVps=data.execution_origin==='vps',origin=onVps?'VPS':'Local';
 const info=data.render||{},task=info.current||{},remote=info.remote||{},queued=Number(info.queued)||0;
 progress.replaceChildren();
 if(task.kind){
   const label=task.kind==='manual'?'Sua marcação':task.kind==='auto'?'Corte automático':'Edição';
   const stage=task.cancel_requested?'Cancelando…':Number(task.progress)>0?Math.min(99,Math.round(task.progress))+'% · '+(task.note||'Preparando'):(task.note||'Preparando');
   const row=el('div',null,'render-progress-row');row.append(el('span','🎬 '+origin+' · '+label+' em edição · '+stage));addRenderCancel(row,task);progress.append(row);
 }else if(queued){
   progress.append(el('div','🎬 '+(onVps?'VPS · ':'')+queued+' edição(ões) aguardando · Preparando','render-progress-label'));
   for(const queuedTask of (info.tasks||[])){if(queuedTask.kind==='manual'&&queuedTask.cancelable===true){const row=el('div','Sua marcação aguardando vaga','render-progress-row');addRenderCancel(row,queuedTask);progress.append(row)}}
 }else{
   progress.replaceChildren();progress.classList.add('hidden');
 }
 if(remote.kind){const job=(data.jobs||[]).find(j=>j.id===remote.job_id);const name=job?.url?.split('/').filter(Boolean).pop()||'Outra live';const row=el('div',null,'render-progress-row');row.append(el('span','☁ VPS · '+name+' · '+Math.min(99,Math.round(Number(remote.progress)||0))+'% · '+(remote.note||'Preparando')));progress.append(row);}
 const last=info.last_result||{};
 if(last.state==='saved'&&Array.isArray(data.clips)&&data.clips.some(c=>c.id===last.clip_id)){
  progress.append(el('div','✓ 100% · Clipe confirmado em Meus cortes','render-progress-label'));
 }else if(last.state==='failed'||last.state==='waiting'){
  progress.append(el('div','Corte anterior: '+(last.message||'Corte ainda não salvo'),'render-progress-label'));
 }
 if(task.kind||remote.kind||queued||last.state==='failed'||last.state==='waiting'||(last.state==='saved'&&data.clips?.some(c=>c.id===last.clip_id)))progress.classList.remove('hidden');
}
const jobs=data.jobs||[];let root=by('jobs');const fingerprint=JSON.stringify(jobs.map(j=>[j.id,j.state,j.message,j.seconds,j.segments,j.camera,j.manual,j.pause_requested,j.stop,j.min_score,liveCycleText(j.live_cycle)]).concat((data.marks||[]).map(m=>[m.id,m.status])));if(st.jobFingerprint===fingerprint)return;st.jobFingerprint=fingerprint;root.replaceChildren();if(!jobs.length){root.append(el('div','Nenhuma transmissão monitorada.','empty'));return}
const activeJobs=jobs.filter(j=>ACTIVE.includes(j.state)||j.state==='PAUSED'),historyJobs=jobs.filter(j=>!ACTIVE.includes(j.state)&&j.state!=='PAUSED');
const groups=activeJobs.length&&historyJobs.length?[['Ativos',activeJobs],['Histórico',historyJobs]]:[[null,jobs]];
for(const [groupLabel,groupJobs] of groups){
 const group=groupLabel?el('section',null,'job-group'):root;
 if(groupLabel){group.append(el('h3',groupLabel,'job-group-title'));root.append(group)}
 for(const j of groupJobs){const card=el('article',null,'job');const head=el('div',null,'jobhead');const identity=jobIdentity(j),heading=el('div',null,'job-heading-copy');heading.append(el('strong',identity.name,'job-identity'),el('span',[identity.platform,identity.kind].filter(Boolean).join(' · '),'job-platform'));head.append(heading,el('span',STATUS[j.state]||j.state,'state '+j.state));card.append(head);
const urlDetails=el('details',null,'job-url-details'),urlSummary=el('summary','URL completa'),urlLink=el('a',j.url);urlLink.href=j.url;urlLink.target='_blank';urlLink.rel='noopener noreferrer';urlLink.title=j.url;urlDetails.append(urlSummary,urlLink);card.append(urlDetails);
if(j.message){if(j.state==='FAILED'||j.state==='RECONNECTING')card.append(el('p',j.message,'jobdesc'));else card.append(studioHelp('Detalhes do monitoramento',j.message,'job:'+j.id));}const foot=el('div',null,'jobfoot');foot.append(el('span',j.segments+' segmentos · '+fmt(j.seconds),'stats'));const cycle=liveCycleText(j.live_cycle);if(cycle)foot.append(el('span',cycle,'tag'));
const marks=(data.marks||[]).filter(m=>m.job_id===j.id);
if(marks.length){
 const waiting=marks.filter(m=>m.status==='pending').length;
 const processing=marks.filter(m=>m.status==='rendering').length;
 const done=marks.filter(m=>m.status==='done').length;
 foot.append(el('span','★ '+done+' pronta(s) · '+(waiting+processing)+' na fila','tag'));
}
const actions=el('div',null,'job-actions action-grid');
if(ACTIVE.includes(j.state)||j.state==='PAUSED'){
 if(ACTIVE.includes(j.state)){const b=actionButton('mark','Marcar 1:30','btn marker',()=>mark(j));b.disabled=!canMark(j);actions.append(b)}
 if(j.manual){const paused=j.state==='PAUSED';const pause=actionButton(paused?'play':'pause',paused?'Retomar':(j.pause_requested?'Salvando pausa…':'Pausar'),'btn',async()=>{pause.disabled=true;try{await api('/api/jobs/'+j.id+'/'+(paused?'resume':'pause'),'POST',{});st.jobFingerprint='';await refresh()}catch(e){notify(e.message,true);pause.disabled=false}});pause.disabled=!!j.pause_requested&&!paused;actions.append(pause)}
 actions.append(actionButton('stop','Parar','btn',async()=>{if(!await appConfirm('Parar monitoramento?','A captura desta live será encerrada. Você poderá retomá-la pelo histórico.','Parar',false,'stop'))return;try{await api('/api/jobs/'+j.id+'/stop','POST',{});await refresh()}catch(e){notify(e.message,true)}}));
 if(ACTIVE.includes(j.state)||j.state==='PAUSED')actions.append(scoreControl('jobs',j));
}else{
 if(j.manual&&j.state==='STOPPED'&&j.stop){const restart=actionButton('play','Retomar monitoramento','btn primary',async()=>{restart.disabled=true;try{const result=await api('/api/jobs/'+j.id+'/restart','POST',{});notify(result.already_active?'Esta live já está sendo monitorada.':'Procurando a live novamente…');st.jobFingerprint='';await refresh()}catch(e){notify(e.message,true)}finally{restart.disabled=false}});actions.append(restart)}
 if(j.manual&&j.state==='STOPPED')actions.append(scoreControl('jobs',j));
 actions.append(actionButton('trash','Excluir histórico','btn danger',async()=>{if(!await appConfirm('Excluir histórico?','Somente este monitoramento será removido do histórico. Os clipes já salvos serão mantidos.','Excluir histórico',true,'trash'))return;try{await api('/api/jobs/'+j.id+'/delete','POST',{});notify('Monitoramento excluído. Clipes preservados.');st.jobFingerprint='';await refresh()}catch(e){notify(e.message,true)}}));
}
card.append(foot,actions);
const layout=el('div',null,'layout-choice'),lbl=el('span','Enquadramento dos próximos cortes: ','layout-label'),select=el('select',null,'layout-select');
const modes=[['auto','Automático inteligente (5 layouts)'],['layout_reaction','1 · Streamer + jogo/react'],['layout_solo','2 · Streamer conversando'],['layout_group','3 · Grupo + conteúdo'],['layout_reaction_large','4 · Reação de impacto'],['layout_content','5 · Conteúdo em destaque']];
for(const [value,text] of modes){const option=el('option',text);option.value=value;select.append(option)}
select.value=j.camera||'auto';select.disabled=!ACTIVE.includes(j.state);
select.addEventListener('change',async()=>{try{await api('/api/jobs/'+j.id+'/camera','POST',{camera:select.value});notify('Enquadramento atualizado para os próximos cortes.')}catch(e){notify(e.message,true)}});
layout.append(lbl,select);card.append(studioHelp('Configurar enquadramento',layout,'layout:'+j.id));group.append(card)}
}
}
function liveEmbed(j){try{const u=new URL(j.url),host=u.hostname.toLowerCase();const segs=u.pathname.split('/').filter(Boolean), first=segs[0]||'';
if(j.platform==='kick'&&first&&/^[\w-]+$/.test(first))return 'https://player.kick.com/'+encodeURIComponent(first)+'?muted=false';
if(j.platform==='twitch'&&first&&/^[\w-]+$/.test(first))return 'https://player.twitch.tv/?channel='+encodeURIComponent(first)+'&parent='+encodeURIComponent(location.hostname)+'&autoplay=false&muted=false';
if(j.platform==='youtube'){
 let vid=u.searchParams.get('v')||((host==='youtu.be')?first:'');if(!vid&&['live','embed','shorts'].includes(first))vid=segs[1];
 if(vid&&/^[a-zA-Z0-9_-]{8,20}$/.test(vid))return 'https://www.youtube-nocookie.com/embed/'+encodeURIComponent(vid)+'?autoplay=0&playsinline=1&vq=hd1080';}
return null}catch(e){return null}}

let liveWide=null;
function fitLandscapeViewport(holder){
 let frame=0;
 const viewport=window.visualViewport;
 const sync=()=>{
  frame=0;
  const width=Math.min(innerWidth,viewport?.width||innerWidth);
  const height=Math.min(innerHeight,viewport?.height||innerHeight);
  if(width<1||height<1)return;
  const video=holder.querySelector('video');
  const ratio=video?.videoWidth&&video.videoHeight?video.videoWidth/video.videoHeight:16/9;
  const mediaWidth=Math.min(width,height*ratio);
  const mediaHeight=Math.min(height,width/ratio);
  for(const [key,value] of [
   ['--wide-w',width],['--wide-h',height],['--wide-x',viewport?.offsetLeft||0],['--wide-y',viewport?.offsetTop||0],
   ['--wide-media-w',mediaWidth],['--wide-media-h',mediaHeight]
  ]){const px=value.toFixed(2)+'px';if(holder.style.getPropertyValue(key)!==px)holder.style.setProperty(key,px);}
 };
 const schedule=()=>{if(!frame)frame=requestAnimationFrame(sync);};
 const events=[ [window,'resize'],[window,'orientationchange'],[viewport,'resize'],[viewport,'scroll'],
   [holder,'loadedmetadata'],[holder,'resize'] ];
 for(const [target,name] of events)target?.addEventListener(name,schedule,true);
 const children=new MutationObserver(schedule);
 children.observe(holder,{childList:true});
 sync();
 return ()=>{
  if(frame)cancelAnimationFrame(frame);
  children.disconnect();
  for(const [target,name] of events)target?.removeEventListener(name,schedule,true);
  for(const key of ['--wide-w','--wide-h','--wide-x','--wide-y','--wide-media-w','--wide-media-h'])holder.style.removeProperty(key);
 };
}


function openLandscape(holder,start,trigger){
 if(liveWide)return;
 if(!holder.querySelector('iframe, video'))start();
 if(!holder.querySelector('iframe, video'))return;
 const close=el('button','×','live-wide-close');
 let timeout,disposeFit;
 const show=()=>{
  holder.classList.remove('live-wide-ui-hidden');
  clearTimeout(timeout);
  timeout=setTimeout(()=>{
   if(document.activeElement!==close)holder.classList.add('live-wide-ui-hidden');
  },2200);
 };
 const clear=()=>{
  clearTimeout(timeout);disposeFit?.();
  holder.removeEventListener('pointerup',show,true);
  holder.removeEventListener('keydown',show,true);
  close.removeEventListener?.('blur',show);
  holder.classList.remove('live-wide-ui-hidden');
 };
 close.type='button';close.setAttribute('aria-label','Sair do modo paisagem');
 close.addEventListener('click',()=>exitLandscape());
 liveWide={holder,close,trigger,history:false,clear};
 holder.append(close);
 holder.addEventListener('pointerup',show,true);
 holder.addEventListener('keydown',show,true);
 close.addEventListener('blur',show);
 show();
 holder.classList.add('live-wide-player');
 document.body.classList.add('live-wide-active');
 disposeFit=fitLandscapeViewport(holder);
 try{history.pushState({...history.state,cortaLiveWide:true},'');liveWide.history=true;}catch(_){}
 document.dispatchEvent(new Event('cortalive:wide'));
 try{window.CortaLiveAndroid?.setLandscape?.(true);}catch(_){}
}
function exitLandscape(fromHistory=false){
 if(!liveWide)return;
 const {holder,close,trigger,history:track,clear}=liveWide;liveWide=null;
 clear();close.remove();holder.classList.remove('live-wide-player');document.body.classList.remove('live-wide-active');
 document.dispatchEvent(new Event('cortalive:wide'));
 try{window.CortaLiveAndroid?.setLandscape?.(false);}catch(_){}
 if(!fromHistory&&track&&history.state?.cortaLiveWide)history.back();
 trigger?.focus({preventScroll:true});
}
window.cortaLiveCloseWide=()=>{if(liveWide)exitLandscape();};
window.addEventListener('popstate',()=>{if(liveWide)exitLandscape(true);});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&liveWide)exitLandscape();});


// CortaLive: private suggestions only. External writes require a deliberate user click.
function kickCommentProposal({now, state, slug, jobId, clips}) {
 const interval=15*60*1000;
 const zone=new Intl.DateTimeFormat('en-CA',{timeZone:'America/Fortaleza',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',hourCycle:'h23'});
 const parts=Object.fromEntries(zone.formatToParts(now).map(p=>[p.type,p.value]));
 const day=parts.year+'-'+parts.month+'-'+parts.day;
 const elapsed=now-Number(state.lastAt||0);
 if(state.day!==day){
  const hour=Number(parts.hour);
  const greeting=hour>=5&&hour<12?'Bom dia':hour>=12&&hour<18?'Boa tarde':'Boa noite';
  return {text:greeting+', pessoal!',label:'Cumprimento conforme o horário',day,clipId:null};
 }
 if(elapsed<interval)return null;
 const normalized=x=>String(x||'').trim().toLowerCase().replace(/^@/,'');
 const fresh=(Array.isArray(clips)?clips:[]).filter(c=>{
  if(!c||typeof c.id!=='string'||c.id===state.clipId||c.reedited||normalized(c.source_platform)!=='kick'||normalized(c.source_name)!==slug)return false;
  if(jobId&&c.job_id&&c.job_id!==jobId)return false;
  const created=Number(c.created)*1000;
  return Number.isFinite(created)&&created<=now&&now-created<=interval;
 }).sort((a,b)=>Number(b.created)-Number(a.created))[0];
 if(!fresh)return null;
 const title=String(fresh.suggested_title||fresh.title||'').trim().slice(0,160);
 const subject=title.toLocaleLowerCase('pt-BR');
 const text=/\b(jogada|partida|golaço|gol|jogo)\b/u.test(subject)?'O que vocês acharam dessa jogada?':
  /\b(react|reação|reage|reagindo)\b/u.test(subject)?'O que vocês acharam dessa reação?':
  /\b(conversa|debate|fala|explica)\b/u.test(subject)?'O que vocês acharam desse assunto?':
  'O que vocês acharam desse momento?';
 return {text,label:'Sugestão baseada em corte recente'+(title?': '+title:''),day,clipId:fresh.id};
}
const kickCommentStates=new Map();
function kickCommentPanel(slug, jobId=null){
 const drawer=el('details',null,'live-kick-chat live-kick-suggestions');
 const summary=el('summary','💬 Sugestões de comentários');
 const help=el('p','Sugestão privada a cada 15 min quando houver contexto. Só envia pela sua conta se você tocar em Enviar.','help');
 const label=el('p','Abra para gerar sua primeira sugestão.','help');
 const field=el('textarea',null,'app-dialog-field');field.rows=2;field.maxLength=500;field.placeholder='Escreva ou ajuste a sugestão';field.setAttribute('aria-label','Mensagem para @'+slug);
 const status=el('p','','help');status.setAttribute('role','status');status.setAttribute('aria-live','polite');
 let sending=false,timer=0,lastSuggestion='';
 const storageKey='cortalive.kick.suggestion.'+slug;
 let state=kickCommentStates.get(slug);
 if(!state){try{state=JSON.parse(sessionStorage.getItem(storageKey)||'{}')||{}}catch(_){state={}};kickCommentStates.set(slug,state)}
 const sync=()=>{send.disabled=sending||!field.value.trim()||field.value.trim().length>500};
 const tick=()=>{
  if(!drawer.isConnected){clearInterval(timer);timer=0;return;}
  if(!drawer.open||st.tab!=='live'||document.hidden)return;
  if(field.value.trim()&&field.value!==lastSuggestion)return; // never erase a draft edited by Leo
  const now=Date.now(),p=kickCommentProposal({now,state,slug,jobId,clips:st.snapshot?.clips});
  if(!p){if(!field.value.trim())label.textContent='Sem novo contexto confirmado; você também pode escrever a mensagem.';return;}
  lastSuggestion=p.text;field.value=p.text;label.textContent=p.label;
  Object.assign(state,{day:p.day,lastAt:now,clipId:p.clipId||state.clipId});
  try{sessionStorage.setItem(storageKey,JSON.stringify(state))}catch(_){}
  sync();
 };
 const send=actionButton('send','Enviar para @'+slug,'btn primary',async event=>{
  // Only an actual human click. Timers and generated drafts never call the chat endpoint.
  if(event.isTrusted!==true||sending||!drawer.isConnected||st.tab!=='live')return;
  const message=field.value.trim();if(!message||message.length>500)return;
  sending=true;sync();status.textContent='Enviando pela conta conectada…';
  try{
   const result=await api('/api/kick/oauth/chat','POST',{channel:slug,message});
   if(result?.sent!==true)throw Error('A Kick não confirmou o envio.');
   status.textContent='Mensagem enviada para @'+slug+'.';
   if(field.value.trim()===message){field.value='';lastSuggestion='';}
  }catch(e){status.textContent=e.message||'Não foi possível enviar. Confira a conta da Kick.';}
  finally{sending=false;sync();}
 });
 drawer.append(summary,help,label,field,send,status);
 field.addEventListener('input',sync);
 drawer.addEventListener('toggle',()=>{
  if(drawer.open){tick();if(!timer)timer=setInterval(tick,15000)}
  else{clearInterval(timer);timer=0}
 });
 sync();return drawer;
}


function installKickAutoPanel(){
 const panel=by('kickPopular');
 if(!panel||location.origin!=='http://127.0.0.1:8766'||by('kickAutoPanel'))return;
 const details=el('details',null,'live-kick-chat');details.id='kickAutoPanel';
 const summary=el('summary','🤖 Chat automático');
 const hint=el('p','Usa sua conta conectada. Apenas canais autorizados e monitorados, com 100 variações por assunto e intervalo mínimo de 7 minutos. Sem contexto novo, não repete mensagens.','help');
 const box=el('div'),status=el('p','','help');status.setAttribute('role','status');
 let busy=false,timer=0;
 async function load(){
  if(busy||!details.open)return;
  busy=true;
  try{
   const data=await api('/api/kick/oauth/auto');
   box.replaceChildren();
   if(!data.configured){status.textContent='Nenhum canal autorizado configurado.';return;}
   status.textContent='';
   for(const row of data.channels||[]){
    const item=el('div',null,'kick-fav-row');
    const title=el('span','@'+row.channel+' · '+(row.enabled?'Ativado':'Desativado'),'help');
    const button=btn(row.enabled?'Desativar':'Ativar','btn',async()=>{
     button.disabled=true;
     try{await api('/api/kick/oauth/auto','POST',{channel:row.channel,enabled:!row.enabled});await load();}
     catch(e){status.textContent=e.message;button.disabled=false;}
    });
    item.append(title,button);box.append(item,el('p',row.status||'','help'));
   }
  }catch(e){status.textContent=e.message;}
  finally{busy=false;}
 }
 const off=btn('Desativar todos','btn danger',async()=>{try{await api('/api/kick/oauth/auto','POST',{channel:'all',enabled:false});await load()}catch(e){status.textContent=e.message;}});
 details.append(summary,hint,box,off,status);
 panel.prepend(details);
 details.addEventListener('toggle',()=>{if(details.open){load();if(!timer)timer=setInterval(load,30000)}else{clearInterval(timer);timer=0}});
}
installKickAutoPanel();

function liveKickSlug(job){
 if(job.platform!=='kick')return null;
 try{const url=new URL(job.url),match=url.pathname.match(/^\/([a-z0-9_-]{1,25})\/?$/i);
 return url.protocol==='https:'&&['kick.com','www.kick.com'].includes(url.hostname)&&!url.username&&!url.password&&match?match[1].toLowerCase():null;}catch(_){return null;}
}
function kickChatHeight(bottom,videoBottom,headerHeight){
 return Math.max(112,Math.floor(bottom-videoBottom-headerHeight-8));
}
const kickReader=(()=>{
 let port=null,slot=null,ticket=0,last=null,lastWide=null,focusedCard=null,oldScroll=0;
 function focusCard(card){
  if(card===focusedCard)return;
  if(focusedCard)focusedCard.classList.remove('kick-chat-focused');
  const entering=!!card&&!focusedCard;
  const leaving=!card&&!!focusedCard;
  focusedCard=card;
  if(entering)oldScroll=window.scrollY;
  document.body.classList.toggle('kick-chat-focus',!!card);
  if(card){card.classList.add('kick-chat-focused');window.scrollTo({top:0,behavior:'instant'});}
  else if(leaving&&!by('tab-live')?.classList.contains('hidden'))window.scrollTo({top:oldScroll,behavior:'instant'});
 }
 const send=value=>{if(port&&last!==value){try{port.postMessage(value);last=value;}catch(_){}}};
 function update(){
  ticket=0;
  const isWide=document.body.classList.contains('live-wide-active');
  if(port&&lastWide!==isWide){try{port.postMessage(isWide?'live-wide:on':'live-wide:off');lastWide=isWide;}catch(_){}}
  const drawer=slot?.closest('details');
  if(!slot?.isConnected||!drawer?.open){slot=null;focusCard(null);send('');return;}
  if(by('tab-live')?.classList.contains('hidden')||isWide||document.fullscreenElement){
   drawer.open=false;drawer.classList.toggle('kick-reader-docked',false);slot=null;focusCard(null);send('');return;
  }
  const blocked=document.hidden||by('sideDrawer')?.getAttribute('aria-hidden')==='false'||
     by('appDialog')?.getAttribute('aria-hidden')==='false'||document.body.classList.contains('clip-player-open');
  drawer.classList.toggle('kick-reader-occluded',blocked);
  if(!port||blocked){send('');return;}
  const w=innerWidth,h=innerHeight,navEl=document.querySelector('.shell-nav');
  const nav=navEl&&getComputedStyle(navEl).position==='fixed'?navEl.getBoundingClientRect():null;
  const bottom=nav?.top>0&&nav.top<h?Math.floor(nav.top):h;
  drawer.style.setProperty('--kick-dock-bottom',Math.max(0,h-bottom)+'px');
  drawer.classList.toggle('kick-reader-docked',true);
  const card=drawer.closest('.livecard');
  const player=card?.querySelector('.liveplayer');
  // Keep the already-running player at the top; hide only nonessential chrome while chatting.
  focusCard(w<700&&h>350&&player?card:null);
  if(focusedCard===card&&player){
   const videoBottom=player.getBoundingClientRect().bottom;
   const headerHeight=drawer.querySelector('summary').getBoundingClientRect().height;
   drawer.style.setProperty('--kick-chat-height',kickChatHeight(bottom,videoBottom,headerHeight)+'px');
  }else drawer.style.removeProperty('--kick-chat-height');
  const r=slot.getBoundingClientRect();
  const x=Math.max(0,Math.ceil(r.left)),y=Math.max(0,Math.ceil(r.top));
  const width=Math.floor(Math.min(r.right,w))-x, height=Math.floor(Math.min(r.bottom,bottom))-y;
  if(width<100||height<105){send('');return;}
  send(JSON.stringify([slot.dataset.kickChannel,x,y,width,height,w,h]));
 }
 const schedule=()=>{if(!ticket)ticket=requestAnimationFrame(update);};
 if(location.origin==='http://127.0.0.1:8766'){
  window.addEventListener('message',e=>{
   if(e.data!=='cortalive-kick-chat-v1'||e.ports.length!==1||
      (e.origin!==location.origin&&!(e.source===null&&(e.origin===''||e.origin==='null'))))return;
   if(port)port.close();port=e.ports[0];last=null;
   lastWide=null;document.documentElement.classList.add('kick-reader-ready');schedule();
  });
  for(const event of ['scroll','resize','focus','pageshow'])window.addEventListener(event,()=>{if(event==='focus'||event==='pageshow'){last=null;lastWide=null;}schedule();},{passive:true,capture:true});
  document.addEventListener('visibilitychange',()=>{last=null;schedule();});
  document.addEventListener('fullscreenchange',schedule);
  document.addEventListener('keydown',e=>{if(e.key==='Escape'&&slot)slot.closest('details').open=false;});
  new MutationObserver(schedule).observe(document.body,{attributes:true,attributeFilter:['class']});
  document.addEventListener('cortalive:wide',schedule);
  for(const id of ['tab-live','sideDrawer','appDialog','livegrid']){
   const node=by(id);if(node)new MutationObserver(schedule).observe(node,id==='livegrid'?{childList:true}:{attributes:true,attributeFilter:['class','aria-hidden']});
  }
 }
 return function build(slug){
  const drawer=el('details',null,'live-kick-chat live-kick-read'),summary=el('summary','Chat da Kick');
  const pane=el('div',null,'kick-reader-slot');pane.dataset.kickChannel=slug;
  const hint=el('p','Para ver o chat aqui, abra a versão 2.8.12 do CortaLive.','help kick-reader-hint');
  drawer.append(summary,pane,hint);
  drawer.addEventListener('toggle',()=>{
   if(drawer.open){
    const old=slot?.closest('details');slot=pane;
    if(old&&old!==drawer)old.open=false;
   }else{
    drawer.classList.toggle('kick-reader-docked',false);
    drawer.classList.toggle('kick-reader-occluded',false);
    if(slot===pane)slot=null;
   }
   schedule();
  });
  return drawer;
 };
})();

function renderPreviews(data){const jobs=(data.jobs||[]).filter(j=>j.state==='PAUSED'||(j.state!=='QUEUED'&&ACTIVE.includes(j.state))).slice(0,3);// A changed list must not reload the players that are already open.
const root=by('livegrid');
const desired=new Set(jobs.map(j=>j.id));
const cards=new Map();
for(const child of Array.from(root.children)){
 const id=child.dataset.liveJob;
 if(desired.has(id))cards.set(id,child);
 else if(jobs.length||id){if(liveWide&&child.contains(liveWide.holder))exitLandscape();child.querySelector('.liveplayer')?.liveSourceDispose?.();child.remove();}
}
if(!jobs.length){
 if(!root.firstElementChild)root.append(el('div','Inicie uma transmissão em Monitorar para assisti-la aqui.','empty'));
 return;
}
for(const j of jobs){if(cards.has(j.id))continue;const c=el('article',null,'livecard');c.dataset.liveJob=j.id;c.liveJobSnapshot=j;const head=el('div',null,'livehead'),identity=el('div',null,'live-identity');const name=compactName(j.url).split(' / ');identity.append(el('small',name.length>1?name[0].replace('.com','').toUpperCase():'TRANSMISSÃO','live-platform'),el('strong',name.length>1?name.slice(1).join(' / '):name[0]));head.append(identity,el('span',STATUS[j.state]||j.state,'state '+j.state));c.append(head);const holder=el('div',null,'liveplayer');holder.id='player-'+j.id;const initial=el('div','Toque em Assistir para abrir o player.','player-empty');holder.append(initial);c.append(holder);
const chatSlug=liveKickSlug(j);
const actions=el('div',null,'player-actions action-grid'),embed=liveEmbed(j);
const fallback=()=>{
 if(!embed){notify('Prévia indisponível no CortaLive para este link.',true);return;}
 const iframe=el('iframe');iframe.title='Live de '+compactName(j.url);
 iframe.setAttribute('allow','autoplay; encrypted-media; picture-in-picture; fullscreen');iframe.setAttribute('allowfullscreen','true');
 iframe.referrerPolicy='strict-origin-when-cross-origin';iframe.src=embed;
 const close=liveWide?.holder===holder?liveWide.close:null;
 holder.replaceChildren(iframe);if(close)holder.append(close);
};
const start=()=>{
 if(holder.querySelector('video')){holder.querySelector('video').play()?.catch(()=>{});return;}
 holder.liveSourceDispose?.();
 const quality=window.CortaLiveLiveQuality;
 if(quality?.qualityPath(c.liveJobSnapshot,location.origin)){
  quality.play(holder,c.liveJobSnapshot,fallback,()=>notify('Qualidade original indisponível agora. Mostrando a prévia dentro do CortaLive.',true));
 }else fallback();
 st.openedPreviews.add(j.id);
};
const play=actionButton('play','Assistir','btn',start);
play.disabled=!embed;actions.append(play);const wide=actionButton('expand','Tela cheia','btn',()=>openLandscape(holder,start,wide));wide.disabled=!embed;actions.append(wide);
const markbtn=actionButton('mark','Marcar 1:30','btn marker',()=>mark(c.liveJobSnapshot));markbtn.dataset.markJob=j.id;actions.append(markbtn);const monitorToggle=actionButton('pause','Pausar','btn',()=>{});monitorToggle.dataset.monitorToggle=j.id;actions.append(monitorToggle);c.append(actions);
const meta=el('div','Recebendo os blocos de vídeo…','live-meta');meta.dataset.progress=j.id;c.append(meta);if(chatSlug&&location.origin==='http://127.0.0.1:8766'){const chatTools=el('section',null,'live-chat-tools');chatTools.setAttribute('aria-label','Interação com a live');chatTools.append(kickReader(chatSlug),kickCommentPanel(chatSlug,j.id));c.append(chatTools);}if(!embed)c.append(el('p','Prévia incorporada indisponível para este link. O monitoramento e as marcações continuam disponíveis.','jobdesc'));root.append(c);cards.set(j.id,c)
}
for(const j of jobs){const box=cards.get(j.id);if(!box)continue;box.liveJobSnapshot=j;const badge=box.querySelector('.livehead .state');if(badge){const label=j.state==='CAPTURING'?'● Gravando':(STATUS[j.state]||j.state);if(badge.textContent!==label)badge.textContent=label;if(badge.className!=='state '+j.state)badge.className='state '+j.state}const meta=box.querySelector('[data-progress]');if(meta)meta.textContent=(STATUS[j.state]||j.state)+' · '+fmt(j.seconds)+' capturados'+(j.last_block_at?' · Último bloco: '+new Date(j.last_block_at*1000).toLocaleTimeString():'');const marker=box.querySelector('[data-mark-job]');if(marker)marker.disabled=!canMark(j);const toggle=box.querySelector('[data-monitor-toggle]');if(toggle){toggle.hidden=!j.manual;toggle.disabled=!j.manual;if(j.manual){const label=j.state==='PAUSED'?'Retomar':(j.pause_requested?'Salvando pausa…':'Pausar');if(toggle.dataset.lastLabel!==label){actionLabel(toggle,j.state==='PAUSED'?'play':'pause',label);toggle.dataset.lastLabel=label;}}toggle.disabled=!j.manual||!!j.pause_requested;toggle.onclick=async()=>{try{await api('/api/jobs/'+j.id+'/'+(j.state==='PAUSED'?'resume':'pause'),'POST',{});await refresh()}catch(e){notify(e.message,true)}}}}
}
function clipPlayerStatus(message,error=false){const status=by('clipPlayerStatus');if(status){status.textContent=message||'';status.classList.toggle('error',!!error)}}
function closeClipPlayer(fromHistory=false){
 if(!st.clipPlayerOpen)return;
 if(st.clipPlayerFullscreen)setClipViewportFullscreen(false);
 const video=by('clipPlayerVideo');if(video){video.pause();video.removeAttribute('src');video.load()}
 by('clipPlayer').classList.add('hidden');by('clipPlayer').setAttribute('aria-hidden','true');
 document.body.classList.remove('clip-player-open');document.body.style.position='';document.body.style.top='';document.body.style.width='';
 st.clipPlayerOpen=false;st.playerStory=null;const y=st.clipScrollY;window.scrollTo(0,y);st.clipPlayerTrigger?.focus({preventScroll:true});st.clipPlayerTrigger=null;
 if(st.clipPlayerHistory&&!fromHistory){st.clipPlayerHistory=false;history.back()}else st.clipPlayerHistory=false;
}
function openClipPlayer(clip,button,storyClips=null){
 const continuing=st.clipPlayerOpen;
 st.playerStory=storyClips;
 document.querySelectorAll('video').forEach(v=>v.pause());
 if(!continuing)st.clipScrollY=window.scrollY||document.documentElement.scrollTop||0;st.clipPlayerOpen=true;
 document.body.style.top='-'+st.clipScrollY+'px';document.body.style.position='fixed';document.body.style.width='100%';document.body.classList.add('clip-player-open');
 const modal=by('clipPlayer'),video=by('clipPlayerVideo'),url='/api/clips/'+clip.id+'/video';
 by('clipPlayerTitle').textContent=clip.series_title||clip.suggested_title||clip.title;by('clipPlayerOrigin').textContent=clipSourceName(clip)+' · '+clipPlatformName(clip)+(clip.source_date?(' · '+new Date(Number(clip.source_date)*1000).toLocaleDateString()):'');st.currentClip=clip;if(!continuing)st.clipPlayerTrigger=button||null;
 video.pause();video.removeAttribute('src');video.removeAttribute('poster');if(pubThumbs.has(clip.id))video.poster=pubThumbs.get(clip.id);video.controls=true;video.playsInline=true;video.preload='metadata';video.muted=false;
 by('clipPlayerTime').textContent='0:00 / '+formatVideoTime(Number(clip.duration)||0);by('clipPlayerSeek').value='0';actionLabel(by('clipPlayerVolume'),'volume','Som');clipPlayerStatus('Carregando vídeo…');
 modal.classList.remove('hidden');modal.setAttribute('aria-hidden','false');
 if(!st.clipPlayerHistory){history.pushState({cortaLiveClipPlayer:true},'','#corte-'+clip.id);st.clipPlayerHistory=true}
 video.src=url;
 const play=video.play();if(play&&typeof play.catch==='function')play.catch(()=>clipPlayerStatus('Toque em reproduzir para iniciar.',false));
 button?.focus({preventScroll:true});
}
const EDIT_LAYOUTS=[['reaction','Streamer + jogo/react'],['solo','Streamer conversando'],['group','Grupo + conteúdo'],['reaction_large','Reação de impacto'],['content','Conteúdo em destaque']];
function choiceField(items,value,label){
 const select=el('select',null,'app-dialog-field');select.setAttribute('aria-label',label);
 for(const [id,name] of items){const o=el('option',name);o.value=String(id);select.append(o)}
 select.value=String(value);return select;
}
const AUTO_EDIT_LABELS={auto_abertura:'Abertura',auto_reacao:'Reação',auto_conteudo:'Conteúdo'};
const isAutoEdit=mode=>Object.hasOwn(AUTO_EDIT_LABELS,mode);
const VARIATION_LABELS={variacao_abertura:'Abertura em destaque',variacao_reacao:'Reação em destaque',variacao_conteudo:'Conteúdo em destaque'};
const isVariation=mode=>Object.hasOwn(VARIATION_LABELS,mode);
const EDIT_ENDINGS=[['extend_10','+10 segundos'],['extend_20','+20 segundos'],['extend_30','+30 segundos']];
async function showClipTools(c,section='all'){
 const base='/api/clips/'+c.id;
 let monitor=0,stopped=false;
 try{
  let data=await api(base+'/tools');
  by('clipPlayerVideo').pause();
  const header=section==='end'?'Cortou antes da hora?':section==='frame'?'Corrigir enquadramento':'Versões e ajustes';
  await appDialog({title:header,message:'Cada correção cria uma versão separada. O original e a publicação não mudam.',kind:'tools',clipTools:true,icon:'edit',build:(body,chrome)=>{
   const message=el('p','','help');message.setAttribute('role','status');message.setAttribute('aria-live','polite');
   const list=el('div',null,'edit-versions');
   let sending=false,loading=false,trackedId=null,waitingAck=null,stale=false;
   const busy=()=>data.edits.some(e=>!isAutoEdit(e.mode)&&['pending','rendering'].includes(e.state));
   const variation=choiceField((data.variation_modes||[]).filter(isVariation).map(mode=>[mode,VARIATION_LABELS[mode]]),(data.variation_modes||[])[0]||'','Tipo de variação');
   const makeVariation=actionButton('edit','Gerar 1 variação','btn primary',()=>queueEdit(variation.value));
   const variationNote=el('p','','help');
   const statusBox=el('div',null,'clip-tools-status');
   const statusTitle=el('strong'),statusDetail=el('span'),statusMode=el('span',null,'clip-tools-status-mode'),statusText=el('div',null,'clip-tools-status-text'),meter=el('progress');
   meter.max=100;meter.setAttribute('aria-label','Progresso informado pelo motor');
   statusText.setAttribute('role','status');statusText.setAttribute('aria-live','polite');statusText.setAttribute('aria-atomic','true');
   statusText.append(statusTitle,statusDetail,statusMode);statusBox.append(statusText,meter);
   statusBox.hidden=true;
   const frame=choiceField(EDIT_LAYOUTS,'content','Novo enquadramento');
   const addTime=choiceField(EDIT_ENDINGS.filter(([mode])=>data.edit_extensions?.includes(mode)),(data.edit_extensions||[])[0]||'','Quanto acrescentar ao final');
   const add=actionButton('edit','Gerar versão com final maior','btn primary',()=>queueEdit(addTime.value));
   const reframe=actionButton('edit','Gerar versão reenquadrada','btn primary',()=>queueEdit(frame.value));
   const frameNote=el('p','Escolha como a imagem deve aparecer na versão corrigida.','help');
   const tailNote=el('p','','help');
   const updated=actionButton('refresh','Atualizar versões','btn',()=>reload(true));
   async function queueEdit(mode){
    if(sending||waitingAck||busy()||!data.original_available||!mode)return;
    sending=true;controls();
    try{
     const {id}=await api(base+'/edit','POST',{mode});
     if(stopped)return;
     if(id){trackedId=id;waitingAck={id,mode,until:Date.now()+30000};}
     message.textContent='';
     await reload(false);
    }catch(e){message.textContent=e.message;}
    finally{sending=false;controls();}
   }
   function controls(){
    const blocked=sending||!!waitingAck||busy()||!data.original_available;
    makeVariation.disabled=variation.disabled=blocked||!variation.options.length;
    variationNote.textContent=data.original_available?'Gera só a variação escolhida.':'A gravação original não está mais disponível.';
    const active=data.edits.find(e=>!isAutoEdit(e.mode)&&['pending','rendering'].includes(e.state));
    if(active)trackedId=active.id;
    const current=active||data.edits.find(e=>e.id===trackedId);
    const mode=current?.mode||waitingAck?.mode;
    const modeName=mode?(EDIT_LAYOUTS.find(x=>x[0]===mode)?.[1]||EDIT_ENDINGS.find(x=>x[0]===mode)?.[1]||VARIATION_LABELS[mode]||''):'';
    const remaining=current?.remaining_percent;
    const percent=current?.state==='rendering'&&Number.isInteger(remaining)&&remaining>=0&&remaining<=100?remaining:null;
    let title='',detail='';
    if(current?.state==='pending'){title='Na fila';detail='Aguardando o início da edição.'}
    else if(current?.state==='rendering'){
     title=current.phase||'Editando';
     detail=percent===null?'Aguardando medição.':percent+'% restantes';
    }else if(current?.state==='done'){title='Versão pronta';detail='Abra Versões para conferir o resultado.'}
    else if(current?.state==='error'){title='Não foi possível editar';detail='Abra Versões para conferir o erro.'}
    else if(waitingAck){title='Na fila';detail='Aguardando confirmação do motor.'}
    else if(sending){title='Enviando pedido';detail='Aguardando resposta do motor.'}
    if(stale&&title)detail+=' Sem atualização; tentando novamente.';
    if(statusTitle.textContent!==title)statusTitle.textContent=title;
    if(statusDetail.textContent!==detail)statusDetail.textContent=detail;
    if(statusMode.textContent!==modeName)statusMode.textContent=modeName;
    statusBox.hidden=!title;
    statusBox.dataset.state=current?.state||(waitingAck?'pending':'sending');
    meter.hidden=current?.state!=='rendering'||percent===null;
    if(!meter.hidden)meter.value=100-percent;
    else meter.removeAttribute('value');
    frame.hidden=reframe.hidden=!data.original_available;
    frame.disabled=reframe.disabled=blocked;
    const canExtend=!!data.original_available&&!!addTime.options.length;
    addTime.hidden=add.hidden=!canExtend;
    addTime.disabled=add.disabled=blocked||!canExtend;
    tailNote.textContent=!data.original_available?'A gravação original não está mais disponível.':!Array.isArray(data.edit_extensions)?'O motor ainda não oferece este ajuste.':!addTime.options.length?'Sem trecho contínuo de pelo menos 10 segundos depois do corte.':'Use apenas trechos que ainda estão na gravação original.';
    frameNote.textContent=data.original_available?'Escolha como a imagem deve aparecer na nova versão.':'A gravação original não está disponível para reenquadrar.';
   }
   function versions(){
    const track=JSON.stringify(data.edits.map(x=>[x.id,x.mode,x.state,x.error]));
    if(list.dataset.edits===track)return;
    list.dataset.edits=track;
    videoCleanup(null,list);
    list.replaceChildren();
    if(!data.edits.length){list.append(el('p','Ainda não há versões alternativas.','help'));return;}
    for(const item of data.edits){
     const label=EDIT_LAYOUTS.find(x=>x[0]===item.mode)?.[1]||EDIT_ENDINGS.find(x=>x[0]===item.mode)?.[1]||VARIATION_LABELS[item.mode]||(isAutoEdit(item.mode)?AUTO_EDIT_LABELS[item.mode]+' · versão anterior':'Versão alternativa');
     const state=({pending:'Na fila',rendering:'Editando',done:'Pronta',error:'Falhou'})[item.state]||'Indisponível';
     const card=el('div',null,'edit-version');
     card.append(el('strong',label+' · '+state));
     if(item.error)card.append(el('p',item.error,'help'));
     if(item.state==='done'){
      const video=el('video');video.controls=true;video.playsInline=true;video.preload='none';video.src='/api/clip-edits/'+item.id+'/video';video.className='alternate-preview';
      video.setAttribute('aria-label','Prévia da versão '+label);
      video.addEventListener('play',()=>document.querySelectorAll('video').forEach(other=>{if(other!==video)other.pause()}));
      card.append(video);
      if(window.CortaLiveAndroid?.shareClip)card.append(actionButton('share','Compartilhar versão','btn',()=>window.CortaLiveAndroid.shareClip(item.id)));
      if(window.CortaLiveAndroid?.downloadClip)card.append(actionButton('download','Baixar versão','btn',()=>window.CortaLiveAndroid.downloadClip(item.id)));
      else{const dl=el('a','Baixar MP4','btn');dl.href='/api/clip-edits/'+item.id+'/video';dl.download='CortaLive-'+item.id+'.mp4';card.append(dl);}
     }
     if(!isAutoEdit(item.mode)&&['done','error'].includes(item.state)){
      let armed=false;
      const del=actionButton('trash','Excluir só esta versão','btn danger',async()=>{
       if(!armed){armed=true;actionLabel(del,'trash','Confirmar exclusão da versão');return;}
       del.disabled=true;
       try{await api('/api/clip-edits/'+item.id+'/delete','POST',{});if(window.CortaLiveAndroid?.deleteManagedCopies)window.CortaLiveAndroid.deleteManagedCopies(item.id);
        message.textContent='Versão excluída. O original continua intacto.';await reload(false);}
       catch(e){message.textContent=e.message;del.disabled=false;}
      });card.append(del);
     }
     list.append(card);
    }
   }
   async function reload(tell){
    if(loading||stopped)return;
    loading=true;updated.disabled=true;
    try{
     const next=await api(base+'/tools');if(stopped)return;
     const value=addTime.value;data=next;stale=false;
     if(waitingAck&&(data.edits.some(e=>e.id===waitingAck.id)||Date.now()>=waitingAck.until)){
      if(!data.edits.some(e=>e.id===waitingAck.id))message.textContent='O motor não confirmou a edição. Confira Versões antes de reenviar.';
      waitingAck=null;
     }
     const enabled=EDIT_ENDINGS.filter(([mode])=>data.edit_extensions?.includes(mode));
     if(enabled.map(x=>x[0]).join(',')!==Array.from(addTime.options,o=>o.value).join(',')){
      addTime.replaceChildren(...enabled.map(([mode,label])=>{const option=el('option',label);option.value=mode;return option;}));
      if(enabled.some(x=>x[0]===value))addTime.value=value;
     }
     versions();controls();
     if(tell)message.textContent='Versões atualizadas.';
    }catch(e){
     if(!stopped){stale=true;controls();if(tell)message.textContent=e.message;}
    }
    finally{loading=false;updated.disabled=false;}
   }
   const framePanel=el('section',null,'edit-quick-panel');
   framePanel.append(el('strong','Enquadrou errado'),frameNote,frame,reframe);
   const endPanel=el('section',null,'edit-quick-panel');
   endPanel.append(el('strong','Cortou antes da hora'),tailNote,addTime,add);
   const variationPanel=el('section',null,'edit-quick-panel');
   if(variation.options.length)variationPanel.append(el('strong','Variação sob pedido'),variationNote,variation,makeVariation);
   const versionsPanel=el('section',null,'clip-tools-versions');
   const versionsHeading=el('div',null,'clip-tools-versions-head');
   versionsHeading.append(el('strong','Versões para comparar'),updated);
   versionsPanel.append(versionsHeading,list);
   const nav=el('nav',null,'clip-tools-nav');nav.setAttribute('aria-label','Ferramentas do clipe');
   const panes=[['frame','Imagem',framePanel],['end','Final',endPanel],
    ...(variation.options.length?[['variation','Variação',variationPanel]]:[]),['versions','Versões',versionsPanel]];
   const selectors=new Map();
   function select(key){
    for(const [id,,pane] of panes){pane.hidden=id!==key;selectors.get(id).setAttribute('aria-pressed',String(id===key));}
   }
   for(const [key,label,pane] of panes){
    pane.dataset.clipToolPane=key;
    const choice=btn(label,'clip-tools-nav-btn',()=>select(key));choice.dataset.clipTool=key;
    selectors.set(key,choice);nav.append(choice);body.append(pane);
   }
   chrome.append(nav,statusBox);
   message.classList.add('clip-tools-message');
   body.prepend(message);
   select(section==='end'||section==='frame'?section:busy()?'versions':variation.options.length?'variation':'frame');
   const rating=el('details',null,'edit-quick-rating');
   rating.append(el('summary','Avaliar este clipe'));
   const moment=choiceField([[0,'Sem avaliação'],[1,'Bom momento'],[-1,'Momento ruim']],data.feedback.moment,'Qualidade do momento');
   const layout=choiceField([['','Sem preferência'],...EDIT_LAYOUTS],data.feedback.layout,'Layout preferido');
   const save=actionButton('check','Salvar avaliação','btn',async()=>{
    save.disabled=true;try{await api(base+'/feedback','POST',{moment:Number(moment.value),layout:layout.value});message.textContent='Avaliação salva.';}catch(e){message.textContent=e.message;}finally{save.disabled=false;}
   });
   rating.append(moment,layout,save);body.append(rating);
   controls();versions();
   monitor=setInterval(()=>{if(waitingAck||busy())reload(false);},2200);
  }});
 }catch(e){notify(e.message,true);}
 finally{stopped=true;clearInterval(monitor);}
}
function videoCleanup(id,root){
 for(const v of root.querySelectorAll('video')){
  if(id!==null&&v.getAttribute('src')!=='/api/clip-edits/'+id+'/video')continue;
  v.pause();v.removeAttribute('src');v.load();
 }
}
by('clipPlayerTools').addEventListener('click',()=>{if(st.currentClip)showClipTools(st.currentClip);});
by('clipFixEnd')?.addEventListener('click',()=>{if(st.currentClip)showClipTools(st.currentClip,'end');});
by('clipFixFrame')?.addEventListener('click',()=>{if(st.currentClip)showClipTools(st.currentClip,'frame');});


function formatVideoTime(value){if(!Number.isFinite(value)||value<0)return'0:00';const n=Math.floor(value),h=Math.floor(n/3600),m=Math.floor(n%3600/60),s=n%60;return h?`${h}:${String(m).padStart(2,'0')}:${String(s).padStart(2,'0')}`:`${m}:${String(s).padStart(2,'0')}`}
// The Android WebChromeClient rotates CustomView to landscape for live
// streams. Clip fullscreen stays in this page and never sends that request.
function setClipViewportFullscreen(enabled){
 st.clipPlayerFullscreen=enabled;st.clipPlayerFullscreenExiting=false;
 by('clipPlayer').classList.toggle('clip-player-viewport-fullscreen',enabled);
 const toggle=by('clipPlayerFullscreen');
 actionLabel(toggle,'expand',enabled?'Sair da tela cheia':'Tela cheia');
 toggle.setAttribute('aria-label',enabled?'Sair da tela cheia':'Tela cheia');
 toggle.setAttribute('aria-pressed',String(enabled));
}
function toggleClipViewportFullscreen(){
 if(!st.clipPlayerOpen)return;
 if(st.clipPlayerFullscreen){
  if(st.clipPlayerFullscreenExiting)return;
  if(st.clipPlayerHistory){st.clipPlayerFullscreenExiting=true;history.back();}
  else setClipViewportFullscreen(false);
  return;
 }
 if(st.clipPlayerHistory)history.pushState({cortaLiveClipPlayer:true,cortaLiveClipFullscreen:true},'');
 setClipViewportFullscreen(true);
}
function syncClipPlayer(){const v=by('clipPlayerVideo');if(!v)return;by('clipPlayerTime').textContent=formatVideoTime(v.currentTime)+' / '+formatVideoTime(v.duration);by('clipPlayerSeek').value=String(v.duration?100*v.currentTime/v.duration:0)}
by('clipPlayerClose').addEventListener('click',()=>st.clipPlayerFullscreen?toggleClipViewportFullscreen():closeClipPlayer());
by('clipPlayer').addEventListener('click',e=>{if(e.target===by('clipPlayer'))closeClipPlayer()});
document.addEventListener('keydown',e=>{if(appDialogKeydown(e))return;if(e.key==='Escape'&&st.drawerOpen){e.preventDefault();closeDrawer()}else if(e.key==='Escape'&&st.clipPlayerOpen){e.preventDefault();if(st.clipPlayerFullscreen)toggleClipViewportFullscreen();else closeClipPlayer()}});
window.addEventListener('popstate',e=>{if(activeAppDialog){finishAppDialog(null,true);return}if(st.drawerOpen)closeDrawer(true);if(st.clipPlayerFullscreen){setClipViewportFullscreen(false);if(e.state?.cortaLiveClipPlayer)return}if(st.clipPlayerOpen&&e.state?.cortaLiveClipFullscreen){setClipViewportFullscreen(true);return}if(st.clipPlayerOpen)closeClipPlayer(true)});
by('clipPlayerPlay').addEventListener('click',()=>{const v=by('clipPlayerVideo');if(v.paused){const p=v.play();if(p&&p.catch)p.catch(()=>clipPlayerStatus('Não foi possível iniciar o vídeo.',true))}else v.pause()});
by('clipPlayerBack').addEventListener('click',()=>{const v=by('clipPlayerVideo');v.currentTime=Math.max(0,(v.currentTime||0)-10)});
by('clipPlayerForward').addEventListener('click',()=>{const v=by('clipPlayerVideo');v.currentTime=Math.min(v.duration||Infinity,(v.currentTime||0)+10)});
by('clipPlayerSeek').addEventListener('input',e=>{const v=by('clipPlayerVideo');if(v.duration)v.currentTime=v.duration*Number(e.target.value)/100});
by('clipPlayerVolume').addEventListener('click',()=>{const v=by('clipPlayerVideo');v.muted=!v.muted;actionLabel(by('clipPlayerVolume'),v.muted?'mute':'volume',v.muted?'Sem som':'Som')});
for(const [id,icon,label] of [['clipPlayerFullscreen','expand','Tela cheia'],['clipPlayerShare','share','Compartilhar'],['clipPlayerDownload','download','Baixar'],['clipPlayerDelete','trash','Excluir']]){const item=by(id);if(item)actionLabel(item,icon,label)}
by('clipPlayerShare').addEventListener('click',()=>{const c=st.currentClip;if(!c)return;if(window.CortaLiveAndroid?.shareClip){try{window.CortaLiveAndroid.shareClip(c.id)}catch(e){notify('Não foi possível compartilhar o MP4.',true)}return}if(navigator.share){navigator.share({title:c.title,text:(c.source_name||'Origem não identificada')+' · CortaLive',url:location.origin+'/api/clips/'+c.id+'/video'}).catch(()=>notify('Compartilhamento cancelado ou indisponível.'))}else notify('O compartilhamento nativo não está disponível neste navegador.',true)});
by('clipPlayerDownload').addEventListener('click',()=>{const c=st.currentClip;if(!c)return;if(window.CortaLiveAndroid?.downloadClip){try{window.CortaLiveAndroid.downloadClip(c.id)}catch(e){notify('Não foi possível baixar o MP4.',true)}return}const a=el('a');a.href='/api/clips/'+c.id+'/video';a.download='CortaLive-'+c.id+'.mp4';a.click()});
by('clipPlayerDelete').addEventListener('click',async()=>{const c=st.currentClip;if(c)await deleteLocalClip(c.id);});
by('clipPlayerFullscreen').addEventListener('click',toggleClipViewportFullscreen);
const playerVideo=by('clipPlayerVideo');['loadedmetadata','durationchange','timeupdate','seeked'].forEach(name=>playerVideo.addEventListener(name,syncClipPlayer));
playerVideo.addEventListener('loadstart',()=>clipPlayerStatus('Carregando vídeo…'));
playerVideo.addEventListener('canplay',()=>clipPlayerStatus(''));
playerVideo.addEventListener('waiting',()=>clipPlayerStatus('Carregando…'));
playerVideo.addEventListener('playing',()=>clipPlayerStatus(''));
playerVideo.addEventListener('ended',()=>{const parts=st.playerStory;if(!st.clipPlayerOpen||!parts)return;const i=parts.findIndex(c=>c.id===st.currentClip?.id);if(i>=0&&i+1<parts.length)openClipPlayer(parts[i+1],null,parts)});
playerVideo.addEventListener('error',async()=>{try{const r=await fetch(playerVideo.currentSrc||playerVideo.src,{method:'GET',credentials:'same-origin',headers:{Range:'bytes=0-0'}});if(r.status===401)clipPlayerStatus('Sessão expirada. Entre novamente para assistir.',true);else if(!r.ok)clipPlayerStatus('O servidor respondeu HTTP '+r.status+' ao abrir o MP4.',true);else clipPlayerStatus('Falha ao decodificar o MP4. Tente novamente.',true)}catch(e){clipPlayerStatus('Não foi possível carregar o MP4. Verifique a conexão.',true)}});
function clipSourceName(clip){const value=String(clip.source_name||'').trim();return !value||value==='Origem não identificada'?'Origem desconhecida':value}
function clipPlatformName(clip){const value=String(clip.source_platform||'').trim().toLowerCase();if(value==='legacy-hybrid')return 'Híbrido';return ({kick:'Kick',twitch:'Twitch',youtube:'YouTube',tiktok:'TikTok'})[value]|| (value?value[0].toUpperCase()+value.slice(1):'Plataforma desconhecida')}
function clipDate(clip){const value=Number(clip.source_date)||Number(clip.created);return value>0?new Date(value*1000).toLocaleDateString():'Data desconhecida'}
let clipThumbObserver=null;
function paintClipThumbnail(button,url){
 if(!button.isConnected)return;
 const image=el('img');image.src=url;image.alt='';image.draggable=false;
 const play=el('span','▶','clip-thumb-play');play.setAttribute('aria-hidden','true');
 button.replaceChildren(image,play);button.classList.add('has-thumbnail');
}
function observeClipThumbnail(button,id){
 if(pubThumbs.has(id)){paintClipThumbnail(button,pubThumbs.get(id));return}
 if(clipThumbObserver)clipThumbObserver.observe(button);
}
function resetClipThumbObserver(){
 if(clipThumbObserver)clipThumbObserver.disconnect();
 clipThumbObserver=null;
 if(typeof IntersectionObserver==='undefined')return;
 clipThumbObserver=new IntersectionObserver(entries=>{
  for(const entry of entries){
   const button=entry.target;
   if(!entry.isIntersecting||st.tab!=='clips'||!button.isConnected)continue;
   clipThumbObserver.unobserve(button);
   pubGetThumbnail(button.dataset.clipId).then(url=>paintClipThumbnail(button,url)).catch(()=>{});
  }
 },{threshold:0.15});
}
function showClipsUnavailable(){if(clipThumbObserver)clipThumbObserver.disconnect();st.clipFingerprint='';if(by('clips'))by('clips').replaceChildren(el('div','Não foi possível carregar os cortes. Verifique a conexão com o motor e tente novamente.','empty clip-load-error'));if(by('total'))by('total').textContent='Indisponível';if(by('countClips'))by('countClips').textContent='—';if(by('menuClipsCount'))by('menuClipsCount').textContent='—'}
function libraryMatches(items){
 const controls=window.CortaLiveClipFilters;
 controls?.sync(items);
 return controls?.filter(items)||items;
}
function paintFilterCount(shown,total,known,unit='vídeos'){
 by('total').textContent=(shown===total?String(total):shown+' de '+total)+' '+unit;
 const hint=by('clipFilterInfo');
 hint.hidden=known===true;
 hint.textContent=known===true?'':'A confirmação das publicações não está disponível neste motor.';
}
const extraClipRows=new Map(),selectedCuts=new Set(),justRemovedCuts=new Set();
let clipSelectMode=false,clipBatchRunning=false,clipSelectingAll=false,clipPageLoading=false,clipPageStarted=false,clipNext=null;
function clipRows(data){
 const out=new Map(extraClipRows);
 for(const c of data.clips||[])out.set(c.id,c);
 return [...out.values()].filter(c=>!justRemovedCuts.has(c.id))
  .sort((a,b)=>b.created-a.created||b.id.localeCompare(a.id));
}
function drawClipBatch(){
 const toggle=by('clipBatchToggle'),bar=by('clipBatchToolbar'),remove=by('clipBatchDelete'),status=by('clipBatchStatus');
 const all=by('clipBatchAll'),clear=by('clipBatchClear'),busy=clipBatchRunning||clipSelectingAll;
 if(!toggle||!remove||!status||!bar||!all||!clear)return;
 toggle.textContent=clipSelectMode?'Cancelar':'Selecionar';
 toggle.setAttribute('aria-pressed',String(clipSelectMode));
 toggle.disabled=busy;bar.hidden=!clipSelectMode;
 all.disabled=busy;all.textContent=clipSelectingAll?'Marcando…':'Marcar todos';
 clear.disabled=busy;clear.hidden=!selectedCuts.size;
 remove.disabled=!selectedCuts.size||busy;
 remove.textContent=clipBatchRunning?'Excluindo…':selectedCuts.size?'Excluir ('+selectedCuts.size+')':'Excluir';
 if(!clipBatchRunning)status.textContent=clipSelectingAll?'Buscando cortes nas páginas…':selectedCuts.size?selectedCuts.size+' selecionados':window.CortaLiveClipFilters?.active()?'Seleção segue os filtros ativos':'Marque cortes ou escolha Marcar todos';
}
function selectScope(){
 return JSON.stringify([seriesView,st.showOldClips,window.CortaLiveClipFilters?.signature()]);
}
async function selectAllCuts(){
 if(!clipSelectMode||clipSelectingAll||clipBatchRunning)return;
 const scope=selectScope(),rows=new Map();clipSelectingAll=true;drawClipBatch();
 try{
  if(seriesView){
   const r=await api('/api/clip-series');
   if(!Array.isArray(r.series))throw Error('Não deu para carregar as continuações.');
   for(const c of r.series.flatMap(x=>x.clips||[]))rows.set(c.id,c);
  }else{
   let cursor=null,pages=0,prev='';
   do{
    if(++pages>200)throw Error('Use um filtro para selecionar menos cortes.');
    const q=cursor?'?'+new URLSearchParams(cursor).toString():'';
    if(pages>1&&q===prev)throw Error('A lista mudou. Tente marcar todos novamente.');
    prev=q;
    const r=await api('/api/clip-library-page'+q);
    if(!Array.isArray(r.clips))throw Error('Não deu para carregar a lista inteira.');
    for(const c of r.clips)rows.set(c.id,c);
    cursor=r.next;
    if(scope!==selectScope()||!clipSelectMode)return;
   }while(cursor);
  }
  if(scope!==selectScope()||!clipSelectMode)return;
  const pool=[...rows.values()].filter(c=>!justRemovedCuts.has(c.id)&&(seriesView||captureVisible(c)));
  const list=window.CortaLiveClipFilters?.filter(pool)||pool;
  selectedCuts.clear();
  for(const c of list)if(/^[a-f0-9]{32}$/.test(c.id))selectedCuts.add(c.id);
  if(!selectedCuts.size)notify('Nenhum corte corresponde a esta lista.');
 }catch(e){notify(e.message,true)}
 finally{clipSelectingAll=false;refreshClipBatch()}
}
by('clipBatchAll')?.addEventListener('click',selectAllCuts);
by('clipBatchClear')?.addEventListener('click',()=>{
 if(!clipBatchRunning&&!clipSelectingAll){selectedCuts.clear();refreshClipBatch()}
});
function refreshClipBatch(){
 st.clipFingerprint='';seriesResultFingerprint='';drawClipBatch();
 if(st.snapshot)renderClips(st.snapshot);
}
by('clipBatchToggle')?.addEventListener('click',()=>{
 clipSelectMode=!clipSelectMode;if(!clipSelectMode)selectedCuts.clear();refreshClipBatch();
});
async function deleteSelectedCuts(){
 if(clipBatchRunning||clipSelectingAll||!selectedCuts.size)return;
 const ids=[...selectedCuts];
 if(!await appConfirm('Excluir '+ids.length+' cortes?',
    'Os cortes selecionados vão para a lixeira por duas horas. Vídeos publicados e gravações brutas não serão apagados.',
    'Excluir selecionados',true,'trash'))return;
 clipBatchRunning=true;drawClipBatch();let done=0,waiting=0,failed=0,protectedCopies=0;
 for(const id of ids){
  by('clipBatchStatus').textContent='Conferindo '+(done+waiting+failed+1)+' de '+ids.length;
  try{
   const r=await api('/api/clips/'+encodeURIComponent(id)+'/delete','POST',{});
   if(r.ok!==true)throw new Error(r.error||'Exclusão não confirmada');
   if(r.trash_expires||r.remote_delete_state==='DONE')done++;else waiting++;
   if(r.managed_gallery_copy_removed===false)protectedCopies++;
   try{if(window.CortaLiveAndroid?.deleteManagedCopies?.(id)===false)protectedCopies++}catch(e){protectedCopies++}
   forgetDeletedCut(id);
  }catch(e){failed++}
 }
 clipBatchRunning=false;if(!selectedCuts.size)clipSelectMode=false;
 refreshClipBatch();await refresh();
 notify([done?done+' movido(s) para a lixeira por 2 horas.':'',
   waiting?waiting+' sem confirmação na VPS.':'',failed?failed+' não concluídos; continuam selecionados.':'',
   protectedCopies?'Há cópias da galeria que precisam de autorização do Android.':''].filter(Boolean).join(' '),failed>0);
}
by('clipBatchDelete')?.addEventListener('click',deleteSelectedCuts);
let clipTrashBusy=false;
async function loadClipTrash(){
 const root=by('clipTrashRows');if(!root||clipTrashBusy)return;
 clipTrashBusy=true;
 try{
  const data=await api('/api/clip-trash');root.replaceChildren();
  if(!data.clips?.length){root.append(el('p','Lixeira vazia.','help'));return}
  for(const c of data.clips){
   const row=el('div',null,'clip-trash-row'),info=el('div',null,'clip-trash-info');
   const minutes=Math.max(1,Math.ceil(c.remaining_seconds/60));
   info.append(el('strong',c.title),el('small',(c.source_name?c.source_name+' · ':'')+minutes+' min para restaurar','help'));
   const button=el('button','Restaurar','btn');button.type='button';
   button.addEventListener('click',async()=>{
    button.disabled=true;
    try{
     const r=await api('/api/clip-trash/'+encodeURIComponent(c.id)+'/restore','POST',{});
     if(r.ok!==true)throw new Error('Restauração não confirmada.');
     justRemovedCuts.delete(c.id);if(r.clip)extraClipRows.set(c.id,r.clip);
     st.clipFingerprint='';notify('Clipe restaurado em Cortes.');await refresh();
     await loadClipTrash();
    }catch(e){notify(e.message,true);button.disabled=false}
   });
   row.append(info,button);root.append(row);
  }
 }catch(e){root.replaceChildren(el('p',e.message,'help'))}
 finally{clipTrashBusy=false}
}
by('clipTrashPanel')?.addEventListener('toggle',()=>{if(by('clipTrashPanel').open)void loadClipTrash()});
setInterval(()=>{if(st.tab==='clips'&&by('clipTrashPanel')?.open)void loadClipTrash()},30000);

by('clipLoadMore')?.addEventListener('click',async()=>{
 if(clipPageLoading||!st.snapshot)return;
 clipPageLoading=true;const button=by('clipLoadMore'),msg=by('clipLoadMoreStatus');
 button.disabled=true;msg.textContent='Carregando mais cortes…';
 try{
  const base=clipRows(st.snapshot);
  const edge=clipPageStarted?clipNext:base.length?{before:base.at(-1).created,id:base.at(-1).id}:null;
  const query=edge?'?'+new URLSearchParams(edge).toString():'';
  const r=await api('/api/clip-library-page'+query);
  if(!Array.isArray(r.clips))throw new Error('Não foi possível carregar os cortes antigos.');
  for(const c of r.clips)if(!justRemovedCuts.has(c.id))extraClipRows.set(c.id,c);
  clipPageStarted=true;clipNext=r.next;msg.textContent='';
 }catch(e){msg.textContent=e.message}
 finally{clipPageLoading=false;button.disabled=false;refreshClipBatch()}
});
function renderClips(data){
 if(!Array.isArray(data.clips)){showClipsUnavailable();return;}
 if(seriesView){
   if(by('clipLoadMore'))by('clipLoadMore').hidden=true;
   drawClipBatch();
   if(seriesCache)paintSeries(seriesCache);
   renderSeries(data);
   return;
 }
 const all=clipRows(data);
 const more=by('clipLoadMore');if(more)more.hidden=seriesView||(clipPageStarted?!clipNext:Number(data.total_clips||0)<=all.length);
 const pool=all.filter(captureVisible);
 drawClipBatch();
 const clips=libraryMatches(pool);
 const sig=JSON.stringify([st.showOldClips,clipSelectMode,window.CortaLiveClipFilters?.signature(),...clips.map(c=>[c.id,c.title,c.series_title,c.suggested_title,c.duration,c.score,c.editorial_state,c.editorial_score,c.editorial_reason,c.transcript?.length||0,c.source_name,c.source_platform,c.source_date,c.created,c.reedited,c.published,c.delivery_origin])]);
 paintFilterCount(clips.length,pool.length,!pool.length||pool.some(c=>c.publication_known===true));
 if(!window.CortaLiveClipFilters?.active()&&Number(data.total_clips)>all.length)
   by('total').textContent=all.length+' de '+Number(data.total_clips)+' cortes';
 if(sig===st.clipFingerprint)return;st.clipFingerprint=sig;
 const root=by('clips');resetClipThumbObserver();root.replaceChildren();
 if(!clips.length){
   const text=pool.length?'Nenhum clipe corresponde a esses filtros.':'Ainda não há cortes salvos. Marque cenas enquanto assiste ou aguarde a análise.';
   root.append(el('div',text,'empty'));return;
 }
 for(const c of clips)appendClipCard(root,c);
}

function appendClipCard(root,c,partLabel,storyClips=null){

  const card=el('article',null,'clip'),vsrc='/api/clips/'+c.id+'/video',preview=btn('▶︎','clip-preview',e=>openClipPlayer(c,e.currentTarget,storyClips));preview.setAttribute('aria-label','Reproduzir '+(c.title||'clipe'));preview.dataset.clipId=c.id;card.append(preview);
  card.classList.toggle('clip-is-selected',selectedCuts.has(c.id));
  if(clipSelectMode){
    const label=el('label',null,'clip-select-choice'),box=el('input');
    box.type='checkbox';box.checked=selectedCuts.has(c.id);
    box.setAttribute('aria-label','Selecionar '+(c.title||'clipe'));
    box.addEventListener('change',()=>{if(box.checked)selectedCuts.add(c.id);else selectedCuts.delete(c.id);card.classList.toggle('clip-is-selected',box.checked);drawClipBatch()});
    label.prepend(box);card.append(label);
  }
  const info=el('div',null,'clip-info');if(partLabel)info.append(el('strong',partLabel,'clip-platform'));info.append(el('strong',clipSourceName(c),'clip-streamer'));info.append(el('h3',String(c.series_title||c.suggested_title||c.title||'Corte sem título'),'clip-title'));
  const origin=el('div',null,'clip-origin');origin.append(el('span',clipPlatformName(c),'clip-platform'));origin.append(el('time',clipDate(c),'clip-date'));info.append(origin);
  if(c.delivery_origin==='vps')origin.append(el('span','Via VPS','clip-origin-vps'));
  if(c.published===true)info.append(publicationBadge());
  const metrics=el('div',null,'clip-metrics');metrics.append(el('span',Math.round(Number(c.duration)||0)+' s','clip-duration'));const score=el('span',c.editorial_state?(c.editorial_score==null?'Avaliação pendente':Number(c.editorial_score).toFixed(1)+' pts de qualidade'):(window.CortaLiveClipFilters?.scoreLabel(c)||'Sem nota'),'clip-score');score.title=c.editorial_reason||'Qualidade editorial considera relevância, narrativa e enquadramento; atividade é uma métrica separada.';metrics.append(score);const metaBar=el('div',null,'clip-card-meta');metaBar.append(metrics);info.append(metaBar);
  const studioEdit=actionButton('edit','Editar no Studio','btn clip-edit-studio',()=>window.CortaLiveStudio?.from(c));studioEdit.setAttribute('aria-label','Editar '+(c.title||'clipe')+' no Studio');info.append(studioEdit);
  const act=el('div',null,'actions clip-actions action-grid');const dl=actionLabel(el('a',null,'btn'),'download','Baixar');dl.href=vsrc;dl.download='CortaLive-'+c.id+'.mp4';dl.onclick=e=>{if(window.CortaLiveAndroid?.downloadClip){e.preventDefault();window.CortaLiveAndroid.downloadClip(c.id)}};act.append(dl);
  act.append(actionButton('share','Compartilhar','btn',()=>{if(window.CortaLiveAndroid?.shareClip)window.CortaLiveAndroid.shareClip(c.id);else if(navigator.share)navigator.share({title:c.title,url:location.origin+vsrc}).catch(()=>{});else notify('Baixe o MP4 para compartilhar.')}));
  act.append(actionButton('edit','Renomear','btn',async()=>{const title=await appInput('Renomear clipe','Digite o novo título.',c.suggested_title||c.title,{maxLength:90});if(title===null)return;try{await api('/api/clips/'+c.id+'/rename','POST',{title:title.trim()});st.clipFingerprint='';notify('Título atualizado.');await refresh()}catch(e){notify(e.message,true)}}));
  act.append(actionButton('trash','Excluir','btn danger',async()=>{await deleteLocalClip(c.id)}));const actions=el('details',null,'clip-actions-box');
  actions.open=false;
  actions.append(el('summary','Ações'),act,studioHelp('Informações do clipe',c.transcript?'Com transcrição':'Sem transcrição','clip:'+c.id));metaBar.append(actions);
  card.append(info);root.append(card);observeClipThumbnail(preview,c.id)
}

function renderChannels(data){
 const root=by('channels');if(!root)return;const channels=data.channels||[];if(by('menuChannelsCount'))by('menuChannelsCount').textContent=channels.length;const active=Number(data.active_captures||0);by('channelCapacity').textContent=Math.min(3,active)+'/3 capturando';
 const notice=by('channelEngineNotice');notice.textContent=data.engine_online===false?'Motor offline — o monitoramento está pausado.':'Motor conectado · monitoramento automático';notice.classList.toggle('offline',data.engine_online===false);notice.title='Detecção experimental; depende do acesso de cada plataforma.';
 const sig=JSON.stringify(channels.map(c=>[c.id,c.display_name,c.state,c.last_checked,c.last_live_at,c.capture_seconds,c.clip_count,c.enabled,c.error,c.min_score]));if(root.dataset.signature===sig)return;root.dataset.signature=sig;root.replaceChildren();if(!channels.length){root.append(el('div','Cadastre um canal para o motor acompanhar as próximas transmissões.','empty'));return}
 const labels={WAITING:'Aguardando',LIVE:'Ao vivo',QUEUED:'Em fila',CONNECTING:'Conectando',CAPTURING:'Gravando',RECONNECTING:'Reconectando',ANALYZING:'Analisando',RENDERING:'Gerando cortes',PAUSED:'Pausado',ERROR:'Erro'};
 for(const c of channels){const card=el('article',null,'channel-card'),head=el('div',null,'channel-head');head.append(el('strong',c.display_name));head.append(el('span',labels[c.state]||c.state,'state '+(c.state||'')));card.append(head);if(c.state==='WAITING')card.append(el('p','Aguardando o início da live','channel-waiting'));if(c.state==='RECONNECTING')card.append(el('p','Verificando conexão. Nova tentativa automática','channel-waiting')); card.append(el('p',c.platform.toUpperCase()+' · '+(c.clip_count||0)+' clipe(s)','channel-meta'));const detail=el('div');detail.append(el('p',c.url,'channel-url'),el('p','Última verificação: '+(c.last_checked?new Date(c.last_checked*1000).toLocaleString():'ainda não verificado'),'channel-meta'),el('p','Última live: '+(c.last_live_at?new Date(c.last_live_at*1000).toLocaleString():'nenhuma detectada')+' · '+fmt(c.capture_seconds||0)+' capturados','channel-meta'));card.append(studioHelp('Detalhes do canal',detail,'channel:'+c.id));if(c.error)card.append(el('p',c.error,'error'));
 const actions=el('div',null,'channel-actions action-grid');actions.append(scoreControl('channels',c));if(c.enabled){actions.append(actionButton('pause','Pausar','btn',()=>channelAction(c,'pause')));if(['QUEUED','CONNECTING','CAPTURING','RECONNECTING','ANALYZING','RENDERING'].includes(c.state))actions.append(actionButton('stop','Parar captura','btn',()=>channelAction(c,'stop')))}else actions.append(actionButton('play','Retomar','btn',()=>channelAction(c,'resume')));actions.append(actionButton('edit','Renomear','btn',async()=>{const name=await appInput('Renomear canal','Digite o nome que será exibido na lista.',c.display_name,{maxLength:100});if(name===null)return;try{await api('/api/channels/'+c.id+'/rename','POST',{name});await refresh()}catch(e){notify(e.message,true)}}));actions.append(actionButton('link','Editar URL','btn',async()=>{const url=await appInput('Editar URL','O canal precisa estar pausado e sem captura.',c.url,{inputType:'url',icon:'link'});if(url===null)return;try{await api('/api/channels/'+c.id+'/edit','POST',{url});await refresh()}catch(e){notify(e.message,true)}}));actions.append(actionButton('trash','Remover','btn danger',async()=>{if(!await appConfirm('Remover canal?','O monitoramento automático será removido. Clipes e histórico serão mantidos.','Remover',true,'trash'))return;try{await api('/api/channels/'+c.id+'/remove','POST',{confirm:true});await refresh()}catch(e){notify(e.message,true)}}));card.append(actions);root.append(card)}
}
async function channelAction(channel,action){try{await api('/api/channels/'+channel.id+'/'+action,'POST',{});notify(action==='stop'?'Captura encerrando; esta live não será reiniciada.':'Estado do canal atualizado.');await refresh()}catch(e){notify(e.message,true)}}
by('channelForm').addEventListener('submit',async e=>{e.preventDefault();const input=by('channelUrl');try{const result=await api('/api/channels','POST',{url:input.value.trim(),min_score:Number(by('channelMinScore').value)});input.value='';notify('Canal cadastrado: '+result.display_name);await refresh()}catch(err){notify(err.message,true)}});

async function resumeIfFallback(data){
 if(true)return;
 st.resumedLocal=true;
 const active=(data.jobs||[]).filter(j=>ACTIVE.includes(j.state));
 if(active.length)return;
 let urls=[];
 try{urls=JSON.parse(window.CortaLiveAndroid.rememberedStreams()||'[]');}catch(e){}
 if(!Array.isArray(urls)||urls.length>3)return;
 for(const url of urls){
   if(typeof url!=='string'||!/^https:\/\//.test(url))continue;
   try{await api('/api/jobs','POST',{url});}catch(e){notify('Falha ao retomar '+url.slice(0,30),true)}
 }
 if(urls.length){notify('Termux: retomando '+urls.length+' live(s) do computador.');st.jobFingerprint='';setTimeout(refresh,1200);}
}
function renderHybridNotice(data){
 if(data.execution_origin==='vps'){
   const n=by('hybridNotice');
   if(n){
    const label=data.engine_online===false?'VPS indisponível · Redmi não grava':'VPS grava e edita · Redmi recebe os cortes';
    if(n.textContent!==label)n.replaceChildren(el('p',label,'channel-meta'));
    n.classList.remove('hidden');
   }
   return;
 }

 const hybrid=data.hybrid||{},sync=hybrid.sync||{},hybridNotice=by('hybridNotice');
 if(hybridNotice){
  const active=(window.CortaLiveAndroid?.backendName?.()||'')==='Híbrido Termux + VPS';
  if(active){
   const signature=JSON.stringify([hybrid.enabled,hybrid.media_consent,sync]);
   if(hybridNotice.dataset.signature===signature){hybridNotice.classList.remove('hidden');return;}
   hybridNotice.dataset.signature=signature;
   let panel=hybridNotice.querySelector('.hybrid-details');
   if(!panel){
    panel=el('details',null,'hybrid-details');
    const summary=el('summary',null,'hybrid-summary');
    const label=el('span',null,'hybrid-summary-label'),help=el('span','?','hybrid-question');
    help.setAttribute('aria-hidden','true');summary.setAttribute('aria-label','Detalhes do modo híbrido');
    summary.append(label,help);panel.append(summary,el('div',null,'hybrid-detail-body studio-help-body'));hybridNotice.replaceChildren(panel);
   }
   panel.querySelector('.hybrid-summary-label').textContent=hybrid.enabled?'Modo híbrido ativo':'Modo híbrido selecionado';
   const body=panel.querySelector('.hybrid-detail-body');
   body.replaceChildren(el('p',hybrid.enabled
    ?'Modo híbrido ativo · Termux captura e renderiza · VPS analisa em paralelo · '+Number(sync.pending_analysis||0)+' análise(s) e '+Number(sync.pending_deletions||0)+' exclusão(ões) locais aguardando confirmação da VPS'+(Number(sync.failed||0)?' · '+Number(sync.failed)+' falha(s) registrada(s)':'')
    :'Modo híbrido selecionado · configure e autorize o envio nas opções de Motores.'+(Number(sync.pending_deletions||0)?' · '+Number(sync.pending_deletions)+' exclusão(ões) ainda aguardando VPS':' ')));
   const recent=(sync.recent||[]).find(item=>['PENDING','RETRY','IN_FLIGHT','SENT'].includes(item.state))||(sync.recent||[]).find(item=>item.state==='FAILED');
   if(recent){
    const stages={queued:'Na fila',preparing:'Preparando mídia',uploading:'Enviando à VPS',received:'Recebido pela VPS',gemini:'Análise Gemini',result:'Resultado pronto',fallback:'Fallback local',error:'Erro'};
    const reasons={PREPARE_TIMEOUT:'o preparo excedeu o limite de tempo',REMOTE_UNAVAILABLE:'a VPS ou a rede está indisponível',REMOTE_PART_CONFLICT:'uma parte enviada não confere',HTTP_403:'a VPS recusou a solicitação',HTTP_404:'a mídia já não existia na VPS',HTTP_429:'limite temporário da VPS',HTTP_507:'espaço livre insuficiente na VPS',REMOTE_ANALYSIS_TIMEOUT:'Gemini não respondeu no prazo',FINAL_CLIP_UNAVAILABLE:'O arquivo deste clipe antigo não está mais disponível'};
    const details=[];details.push(recent.action==='DELETE'?'Exclusão remota':'Análise');if(recent.stage)details.push(stages[recent.stage]||'Sincronização');if(Number(recent.attempts)>0)details.push(Number(recent.attempts)+' tentativa(s) de envio');if(Number(recent.polls)>0)details.push(Number(recent.polls)+' consulta(s) de estado');
    if(Number(recent.bytes_transferred)>0)details.push((Number(recent.bytes_transferred)/1048576).toFixed(1)+' MiB enviados');
    if(Number(recent.prep_ms)>0)details.push('preparo '+(Number(recent.prep_ms)/1000).toFixed(1)+'s');
    if(Number(recent.upload_ms)>0)details.push('envio '+(Number(recent.upload_ms)/1000).toFixed(1)+'s');
    if(Number(recent.gemini_wait_ms)>0)details.push('espera/análise '+(Number(recent.gemini_wait_ms)/1000).toFixed(1)+'s');
    if(recent.state==='FAILED'){const safeCode=/^[A-Z][A-Z0-9_]{1,63}$/.test(String(recent.last_error||''))?String(recent.last_error):'';if(reasons[recent.last_error])details.push(reasons[recent.last_error]);else if(!safeCode)details.push('falha técnica registrada');if(safeCode)details.push('Código técnico: '+safeCode)}
    body.append(el('p',details.join(' · ')));
    if(recent.state==='FAILED'&&recent.action==='ANALYZE'&&hybrid.enabled&&hybrid.media_consent&&recent.last_error!=='FINAL_CLIP_UNAVAILABLE'){
     const retry=btn('Tentar análise novamente','btn',async()=>{retry.disabled=true;try{const result=await api('/api/hybrid/retry-analysis','POST',{clip_id:recent.clip_id});if(result.retried)notify('Análise retentada para o mesmo clipe.');else notify('A mídia original não está mais disponível para retry.',true);await refresh()}catch(e){notify(e.message,true)}finally{retry.disabled=false}});
     body.append(retry);
    }
   }
   if(Number(sync.pending_deletions||0)>0&&Number(sync.failed||0)>0){
    const retry=btn('Tentar exclusões pendentes','btn',async()=>{retry.disabled=true;try{await api('/api/hybrid/retry-deletions','POST',{});await refresh()}catch(e){notify(e.message,true);retry.disabled=false}});
    body.append(retry);
   }
   hybridNotice.classList.remove('hidden');
  }else{hybridNotice.classList.add('hidden');hybridNotice.querySelector('.hybrid-details')?.removeAttribute('open');}
 }
}
function update(data){st.snapshot=data;renderHybridNotice(data);
 try{
  if(window.CortaLiveAndroid?.rememberActive&&!window.CortaLiveAndroid.isFallback()){
    window.CortaLiveAndroid.rememberActive(JSON.stringify((data.jobs||[]).filter(j=>ACTIVE.includes(j.state)).map(j=>j.url).slice(0,3)));
  }
 }catch(e){}
 /* Never start the same stream on two motors without confirmation. */ const jobs=data.jobs||[],hasClips=Array.isArray(data.clips),clips=hasClips?data.clips.filter(captureVisible):[];const captures=Number(data.active_captures??jobs.filter(x=>ACTIVE.includes(x.state)&&x.state!=='QUEUED').length);by('countRunning').textContent=Math.min(3,captures)+'/3';by('countClips').textContent=hasClips?Number(data.total_clips??clips.length):'—';if(by('clipsCount'))by('clipsCount').textContent=hasClips?Number(data.total_clips??clips.length):'—';by('menuClipsCount').textContent=hasClips?Number(data.total_clips??data.clips.length):'—';by('menuLiveCount').textContent=Math.min(3,captures);by('seconds').textContent=fmt(jobs.reduce((a,j)=>a+(j.seconds||0),0));renderJobs(data);renderPreviews(data);renderClips(data);renderChannels(data);renderResourceSettings(data)}
function formatMemory(kb){return kb!==null&&kb!==undefined&&Number.isFinite(Number(kb))?`${(Number(kb)/1048576).toFixed(2)} GB`:'—'}
function renderResourceSettings(data){
 const mode=data.resource_mode||{},render=data.render||{},current=render.current||{},own=mode.own_processes||{};
 if(by('resourceModeEnabled'))by('resourceModeEnabled').checked=mode.enabled===true;
 if(by('resourceSafeOptimization')){by('resourceSafeOptimization').checked=mode.safe_optimization===true;by('resourceSafeOptimization').disabled=mode.enabled!==true}
 const memValue=value=>value===null||value===undefined?NaN:Number(value);
 const ramTotal=memValue(mode.ram_total_kb),ramAvailable=memValue(mode.ram_available_kb),swapTotal=memValue(mode.swap_total_kb),swapFree=memValue(mode.swap_free_kb);
 const ramUsed=Number.isFinite(ramTotal)&&Number.isFinite(ramAvailable)?Math.max(0,ramTotal-ramAvailable):null;
 const swapUsed=Number.isFinite(swapTotal)&&Number.isFinite(swapFree)?Math.max(0,swapTotal-swapFree):null;
 const pressureLabels={normal:'Normal',high:'Alta',unavailable:'Indisponível'};
 if(by('resourceMetrics')){
  const metrics=[['RAM física',`${formatMemory(ramUsed)} usada estimada · ${formatMemory(mode.ram_available_kb)} disponível`],['Swap',`${formatMemory(swapUsed)} usada · ${formatMemory(mode.swap_free_kb)} livre`],['Pressão',pressureLabels[mode.pressure]||'Indisponível'],['Processos CortaLive',`${formatMemory(own.rss_kb)} RSS · ${formatMemory(own.pss_kb)} PSS · ${formatMemory(own.swap_kb)} swap`],['Capturas',`${Number(data.active_captures)||0} ativas`],['Fila de render',`${current.kind?current.kind+' em andamento':'ociosa'} · ${Number(render.queued)||0} aguardando`]];
  by('resourceMetrics').replaceChildren(...metrics.map(([label,value])=>{const item=el('div',null,'resource-metric');item.append(el('span',label),el('strong',value));return item}));
 }
 if(by('resourceReason'))by('resourceReason').textContent=mode.deferred_reason||'Sem adiamentos por memória.';
}
async function saveResourceMode(){try{const result=await api('/api/resource-mode','POST',{enabled:by('resourceModeEnabled').checked,safe_optimization:by('resourceSafeOptimization').checked});if(st.snapshot){st.snapshot.resource_mode=result.resource_mode;renderResourceSettings(st.snapshot)}notify('Modo CortaLive atualizado.')}catch(e){notify(e.message,true);await refresh()}}
function engineLabel(){
 const raw=window.CortaLiveAndroid?.backendName?.()||'Servidor remoto';
 return raw==='Termux'?'Termux local':raw==='Codespaces'?'Codespaces · nuvem':raw==='PC auxiliar'?'PC auxiliar':raw;
}
function updateEngineLabels(){
 const label=engineLabel();
 if(by('engineLabel'))by('engineLabel').textContent=label;
 if(by('loginEngine'))by('loginEngine').textContent=label;
}
async function refresh(){
 if(st.hasPending)return;
 st.hasPending=true;
 let data;
 try{data=await api('/api/status')}
 catch(e){
   by('server').textContent='● Sem conexão';by('server').classList.remove('online');
   for(const id of ['countRunning','menuLiveCount','menuClipsCount','menuChannelsCount','channelCapacity'])if(by(id))by(id).textContent='—';
   if(!st.snapshot)showClipsUnavailable();
   else {by('main').classList.add('snapshot-stale');}
   if(st.snapshot?.execution_origin==='vps')showVpsRenderProgress({engine_online:false});
   else if(by('renderProgress')){by('renderProgress').replaceChildren(el('span','Motor offline · estado da edição indisponível.'));by('renderProgress').classList.remove('hidden')}
   if(by('channelEngineNotice')){by('channelEngineNotice').textContent='Motor offline — monitoramento automático indisponível.';by('channelEngineNotice').classList.add('offline')}
   if(st.authed){st.failedRefresh++;by('formerror').textContent='Sem resposta do motor. Dados anteriores preservados; tentando reconectar.';}
   renderConnection(false);
   return;
 }finally{st.hasPending=false}
 if(st.failedRefresh)by('formerror').textContent='';
 ready();st.failedRefresh=0;by('main').classList.remove('snapshot-stale');renderConnection(true);by('server').textContent='● '+engineLabel();updateEngineLabels();by('server').classList.add('online');update(data)
}
updateEngineLabels();
by('loginform').addEventListener('submit',async e=>{
 e.preventDefault();by('loginerror').textContent='';
 const password=by('password').value.trim();
 try{
   await api('/api/login','POST',{key:password});
   try{window.CortaLiveAndroid?.rememberPairing?.(password)}catch(ignored){}
   by('password').value='';ready();refresh();
 }catch(err){by('loginerror').textContent=err.message}
});
by('startform').addEventListener('submit',async e=>{e.preventDefault();if(st.busy)return;st.busy=true;by('start').disabled=true;by('formerror').textContent='';try{await api('/api/jobs','POST',{url:by('url').value.trim(),min_score:Number(by('startMinScore').value)});by('url').value='';st.jobFingerprint='';tab('monitor');notify('Monitoramento adicionado. Aguarde os primeiros blocos.');await refresh()}catch(err){by('formerror').textContent=err.message}finally{st.busy=false;by('start').disabled=false}});
let lastRefreshOk=0;
function renderConnection(ok){
 const node=by('connectionNotice');if(!node)return;
 if(ok){lastRefreshOk=Date.now();node.classList.add('hidden');return}
 const time=lastRefreshOk?new Date(lastRefreshOk).toLocaleTimeString():'ainda não confirmado';
 node.textContent='Reconectando · última atualização: '+time+'. Os dados exibidos podem estar desatualizados.';
 node.classList.remove('hidden');
}
function diagnosticRows(d){
 const p=d.publisher||{},h=d.hybrid||{},s=d.storage||{};
 const label={active:'Ativo',offline:'Parado',paused:'Pausado',unknown:'Não confirmado'};
 return [
 [d.execution_origin==='vps'?'Armazenamento VPS':'Armazenamento do motor',Number.isFinite(s.free)?(s.free/1073741824).toFixed(1)+' GB livres':'Indisponível'],
 ...(d.redmi_storage?[['Armazenamento Redmi',Number.isFinite(d.redmi_storage.free)?(d.redmi_storage.free/1073741824).toFixed(1)+' GB livres':'Indisponível']]:[]),
 ['Renderização',d.render?.engine_online===false?'VPS não confirmada':d.render?.active?'Em andamento':'Ociosa'],
 ['Edições na fila',String(d.render?.queued??'—')],
 ['Analisador',p.available?label[p.context]||'Não confirmado':'Indisponível'],
 ['Serviço de envio',p.available?(p.paused?'Envios pausados':label[p.sender]||'Não confirmado'):'Indisponível'],
 ['Clipes para revisão com arquivo',String(p.review_available??'—')],
 ['Registros sem arquivo (histórico)',String(p.review_missing??'—')],
 [h.legacy?'Análises do motor antigo':'Análises híbridas pendentes',String(h.pending_analysis??'—')],
 [h.legacy?'Exclusões do motor antigo':'Exclusões pendentes',String(h.pending_delete??'—')],
 [h.legacy?'Falhas do motor antigo':'Falhas híbridas atuais',String(h.failed??'—')],
 ['Falhas antigas sem arquivo',String(h.historical_unavailable??'—')]
 ];
}
async function runDiagnostics(){
 const b=by('diagnosticsRefresh'),root=by('diagnosticsResults'),status=by('diagnosticsStatus');b.disabled=true;status.textContent='Consultando o motor…';
 try{const d=await api('/api/diagnostics');root.replaceChildren(...diagnosticRows(d).map(([k,v])=>{const item=el('div',null,'resource-metric');item.append(el('span',k),el('strong',v));return item}));status.textContent='Verificado às '+new Date(d.checked_at*1000).toLocaleTimeString()+(d.queue_unavailable?' · leitura da fila indisponível':'')+'. Não testa o Gemini nem envia vídeos.'}
 catch(e){status.textContent='Não foi possível verificar: '+e.message}
 finally{b.disabled=false}
}
async function loadStreamerStats(){
 const root=by('streamerStats'),button=by('streamerStatsRefresh');button.disabled=true;
 try{
  const data=await api('/api/streamer-stats');root.replaceChildren();
  if(!data.streamers.length)root.append(el('p','Ainda não há cortes ou avaliações neste motor.','help'));
  for(const item of data.streamers){
   const card=el('div',null,'resource-metric');
   card.append(el('strong',(item.source_name||'Origem desconhecida')+' · '+(item.source_platform||'').toUpperCase()),el('span',item.clips+' corte(s) salvo(s) · Nota média '+(item.avg_score===null?'—':Number(item.avg_score).toFixed(1))),el('span','Avaliações: '+(item.liked||0)+' boas · '+(item.disliked||0)+' ruins'));
   root.append(card);
  }
 }catch(e){root.textContent=e.message}finally{button.disabled=false}
}
by('streamerStatsRefresh').addEventListener('click',loadStreamerStats);
by('diagnosticsRefresh').addEventListener('click',runDiagnostics);
by('refresh').addEventListener('click',refresh);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh()});
refresh();setInterval(()=>{if(st.authed&&!document.hidden)refresh()},5000);


let seriesView=false;
let seriesRequest=0;
let seriesFingerprint='';
let seriesCache=null;
let seriesBusy=false;
let seriesResultFingerprint='';

async function renderSeries(data){
 if(seriesBusy)return;
 seriesBusy=true;
 const request=++seriesRequest;
 const root=by('clips');
 try {
  const result=await api('/api/clip-series');
  if(!seriesView || request!==seriesRequest)return;
  seriesCache=result;
  paintSeries(result);
 }catch(error){
  if(!seriesView || request!==seriesRequest)return;
  seriesFingerprint='';
  seriesResultFingerprint='';if(!seriesCache)root.replaceChildren(el('p','Histórico indisponível. '+error.message,'empty'));
 }finally{seriesBusy=false;if(seriesView&&request!==seriesRequest&&st.snapshot)renderSeries(st.snapshot)}
}
function paintSeries(result){
  if(!seriesView)return;
  const root=by('clips');
  const all=result.series.flatMap(s=>s.clips).filter(c=>!justRemovedCuts.has(c.id)),filtered=libraryMatches(all), show=new Set(filtered.map(c=>c.id));
  const fingerprint=JSON.stringify([clipSelectMode,window.CortaLiveClipFilters?.signature(),...result.series.map(s=>[s.id,s.title,s.closed,s.clips.map(c=>[c.id,c.title,c.series_title,c.score,c.editorial_state,c.editorial_score,c.reedited,c.published])])]);
  paintFilterCount(filtered.length,all.length,result.publication_known,'partes');
  if(seriesResultFingerprint===fingerprint)return;
  seriesResultFingerprint=fingerprint;
  const openKeys=new Set([...root.querySelectorAll('details[data-story-key][open]')].map(d=>d.dataset.storyKey));
  root.replaceChildren();
  resetClipThumbObserver();
  if(!filtered.length)root.append(el('p',all.length?'Nenhuma parte corresponde a esses filtros.':'Ainda não há continuações identificadas.','empty'));
  const streamers=new Map();
  for(const series of result.series){
   const matches=series.clips.filter(c=>show.has(c.id));if(!matches.length)continue;
   const first=series.clips[0], name=clipSourceName(first)+' · '+clipPlatformName(first), date=clipDate(first);
   if(!streamers.has(name)){
    const d=el('details');d.dataset.storyKey='stream:'+name;d.open=openKeys.has(d.dataset.storyKey)||Boolean(window.CortaLiveClipFilters?.active());d.append(el('summary',name));root.append(d);streamers.set(name,{node:d,dates:new Map()});
   }
   const group=streamers.get(name);
   if(!group.dates.has(date)){
    const d=el('details');d.dataset.storyKey='date:'+name+':'+date;d.open=openKeys.has(d.dataset.storyKey)||Boolean(window.CortaLiveClipFilters?.active());d.append(el('summary',date));group.node.append(d);group.dates.set(date,d);
   }
   const section=el('details');section.dataset.storyKey='story:'+series.id;section.open=openKeys.has(section.dataset.storyKey)||Boolean(window.CortaLiveClipFilters?.active());
   section.append(el('summary',series.title+' · '+series.clips.length+' partes'+(series.closed?' · Finalizada':'')));
   const cards=el('div',null,'clipgrid');
   section.append(btn('▶ Assistir desde a Parte 1','btn',e=>openClipPlayer(first,e.currentTarget,series.clips)));
   matches.forEach(clip=>appendClipCard(cards,clip,clip.series_label||null,series.clips));
   section.append(cards);group.dates.get(date).append(section);
  }
}

function selectClipView(value){
 seriesView=value;
 seriesRequest++;
 seriesFingerprint='';
 seriesResultFingerprint='';
 st.clipFingerprint='';
 by('allClipView').setAttribute('aria-pressed',String(!value));
 by('seriesClipView').setAttribute('aria-pressed',String(value));
 by('showAllClips').hidden=value;
 by('clips').replaceChildren();
 if(st.snapshot)renderClips(st.snapshot);
}
by('allClipView').addEventListener('click',()=>selectClipView(false));
by('seriesClipView').addEventListener('click',()=>selectClipView(true));

by('showAllClips').addEventListener('click',()=>{st.showOldClips=!st.showOldClips;by('showAllClips').textContent=st.showOldClips?'Só selecionados':'Ver antigos';st.clipFingerprint='';if(st.snapshot)update(st.snapshot)});

if(by('changeEngine'))by('changeEngine').addEventListener('click',()=>{
 if(window.CortaLiveAndroid?.openEngineMenu)window.CortaLiveAndroid.openEngineMenu();
 else notify('A seleção de motores está no aplicativo Android.');
});
by('openSettings').addEventListener('click',()=>{closeDrawer();tab('settings')});
by('copyBobeIntro')?.addEventListener('click',async()=>{
  const text=by('bobeIntroText'), status=by('bobeIntroStatus'), button=by('copyBobeIntro');
  const copied=()=>{text.classList.add('hidden');status.textContent='Copiado. Abra o Bobe, cole a introdução e envie.';};
  try{
    if(navigator.clipboard?.writeText){
      await navigator.clipboard.writeText(text.value);
      copied();return;
    }
  }catch(e){}
  // Android WebViews and non-HTTPS LAN pages may not expose Clipboard API.
  text.classList.remove('hidden');
  text.focus({preventScroll:true});
  text.select();
  try{
    if(document.execCommand('copy')){copied();button.focus({preventScroll:true});return;}
  }catch(e){}
  status.textContent='A introdução está selecionada. Toque em Copiar e depois abra o Bobe.';
});
async function loadGeminiSettings(){
 try{
  const x=await pubApi('/api/publisher/gemini');
  st.geminiProfiles=x.quota_by_model||{};st.geminiUsageByModel=x.usage_by_model||{};
  by('geminiEnabled').checked=x.enabled===true;by('geminiFreeProject').checked=x.free_project_confirmed===true;by('geminiGoogleConsent').checked=x.google_media_consent===true;
  by('geminiModel').value=x.model||'gemini-3.5-flash-lite';loadGeminiQuotaFields();
  by('geminiGoal').value=String(x.daily_goal||25);by('geminiUploadRate').value=String(x.upload_kib_per_second||512);
  const setup=x.configured?`Chave configurada (${x.key_masked}); modelo: ${x.model}. Fila ${JSON.stringify(x.queue||{})}; erros ${x.errors||0}; tokens devolvidos ${x.usage?.input_tokens_returned||0}/${x.usage?.output_tokens_returned||0}.`:'Chave não configurada; cotas desconhecidas. O Gemini permanece desativado.';
  const profile=x.quota_by_model?.[x.model]||{};const used=x.usage_by_model?.[x.model]||{};
  const usage=`Cotas deste modelo/projeto RPM ${profile.rpm??'?'}/${used.rpm_used??'?'} · TPM ${profile.tpm??'?'}/${used.tpm_reserved??'?'} · RPD ${profile.rpd??'?'}/${used.rpd_used??'?'}.`;
  const gate=`Projeto local ${x.project_ref||'não identificado'}. `+(x.generation_eligible?'Geração elegível, sujeita à disponibilidade real do projeto.':'Geração bloqueada: confirme consentimento e cotas específicas deste modelo/projeto.');
  const legacy=x.legacy_model?` Perfil ${x.legacy_model} preservado; ele não será chamado novamente.`:'';
  by('geminiState').textContent=setup+' '+usage+' '+gate+legacy+(x.timezone_ready?'':' Fuso IANA indisponível; instale com: '+(x.timezone_install||'python -m pip install tzdata'));
 }catch(e){by('geminiState').textContent='Estado Gemini desconhecido: '+e.message}
}
function loadGeminiQuotaFields(){const model=by('geminiModel').value,profile=st.geminiProfiles?.[model]||{};by('geminiRpm').value=profile.rpm??'';by('geminiTpm').value=profile.tpm??'';by('geminiRpd').value=profile.rpd??'';by('geminiQuotaConfirmed').checked=profile.source==='ai_studio_confirmed'}
function geminiPayload(){const n=id=>{const v=by(id).value.trim();return v?Number(v):null};return {api_key:by('geminiKey').value,model:by('geminiModel').value,enabled:by('geminiEnabled').checked,free_project_confirmed:by('geminiFreeProject').checked,google_media_consent:by('geminiGoogleConsent').checked,quota_confirmed:by('geminiQuotaConfirmed').checked,rpm:n('geminiRpm'),tpm:n('geminiTpm'),rpd:n('geminiRpd'),daily_goal:Number(by('geminiGoal').value),upload_kib_per_second:Number(by('geminiUploadRate').value)}}
by('geminiModel').addEventListener('change',loadGeminiQuotaFields);
by('geminiKey').addEventListener('input',()=>{by('geminiRpm').value='';by('geminiTpm').value='';by('geminiRpd').value='';by('geminiQuotaConfirmed').checked=false});
by('geminiSave').addEventListener('click',async()=>{try{const result=await pubApi('/api/publisher/gemini/settings','POST',geminiPayload());by('geminiKey').value='';notify('Configuração salva localmente. A chave não é exibida novamente.');await loadGeminiSettings()}catch(e){notify(e.message,true)}});
by('geminiTest').addEventListener('click',async()=>{try{await pubApi('/api/publisher/gemini/settings','POST',geminiPayload());by('geminiKey').value='';const result=await pubApi('/api/publisher/gemini/test','POST',{});by('geminiState').textContent=result.message+(result.models?.length?' Modelos listados: '+result.models.join(', ')+'.':'')+(result.error_code?' Código: '+result.error_code+(result.error_reason?' · motivo: '+result.error_reason:'')+'.':'')}catch(e){by('geminiState').textContent='Verificação de listModels não concluída: '+e.message}});
by('geminiRemove').addEventListener('click',async()=>{if(!await appConfirm('Remover chave Gemini?','A chave armazenada neste aparelho será removida.','Remover chave',true,'trash'))return;try{await pubApi('/api/publisher/gemini/settings','POST',{remove_key:true});by('geminiKey').value='';by('geminiEnabled').checked=false;notify('Chave removida.');await loadGeminiSettings()}catch(e){notify(e.message,true)}});
by('resourceModeEnabled').addEventListener('change',saveResourceMode);
by('resourceSafeOptimization').addEventListener('change',saveResourceMode);
by('settingsMotors').addEventListener('click',()=>{if(window.CortaLiveAndroid?.openSettings)window.CortaLiveAndroid.openSettings();else notify('A seleção de motores está disponível no aplicativo Android.')});

by('openEngineMenu').addEventListener('click',()=>{if(window.CortaLiveAndroid?.openEngineMenu)window.CortaLiveAndroid.openEngineMenu();else notify('Controle de motores disponível no aplicativo Android.');});

const openCloud=()=>{if(window.CortaLiveAndroid?.openCodespaceBrowser)window.CortaLiveAndroid.openCodespaceBrowser();
else window.open('https://github.com/codespaces','_blank','noopener,noreferrer')};
if(by('openCloudBrowser'))by('openCloudBrowser').addEventListener('click',openCloud);

window.CortaLiveClipFilters?.mount(by('clipFilters'),()=>{
 const badge=by('clipFilterBadge');
 if(badge){
   let n=0;
   try{n=JSON.parse(window.CortaLiveClipFilters.signature()).filter(Boolean).length;}catch(_){}
   badge.hidden=!n;badge.textContent=n||'';badge.setAttribute('aria-label',n+' filtros ativos');
 }
 if(!st.snapshot)return;
 if(seriesView){if(seriesCache)paintSeries(seriesCache);return;}
 renderClips(st.snapshot);
});
const RENDER_STATUS_INFO={queued:'Na fila',analysis:'Em análise',rendering:'Renderizando',waiting:'Aguardando',missing_source:'Sem gravação suficiente',failed:'Falhou'};
let renderItemsBusy=false;
async function renderDetailsNow(){
 const summary=by('clipRenderDetails'), output=by('clipRenderItems'), message=by('clipRenderReportStatus'), reload=by('clipRenderRefresh');
 if(!summary.open||renderItemsBusy)return;
 renderItemsBusy=true;reload.disabled=true;
 try{
  const data=await api('/api/render-diagnostics');
  if(!summary.open)return;
  output.replaceChildren();
  for(const task of data.tasks||[]){
   const box=el('article',null,'management-row');
   const title=({manual:'Marcação',edit:'Versão alternativa',auto:'Corte automático'})[task.kind]||'Corte';
   const j=(st.snapshot?.jobs||[]).find(row=>row.id===task.job_id);
   const name=j?jobIdentity(j).name:task.source_name;
   const stage=RENDER_STATUS_INFO[task.state]||'Estado não identificado';
   box.append(el('strong',title+(name?' · '+name:'')),el('span',stage+(Number.isFinite(task.progress)?' · '+Math.min(100,Math.max(0,Math.round(task.progress)))+'%':''),'state'),el('p',task.message||'Sem detalhes adicionais.','help'));
   if(task.can_retry&&task.id){
    const retry=actionButton('refresh','Tentar de novo','btn',async()=>{
     retry.disabled=true;
     try{await api('/api/render-diagnostics/retry','POST',{kind:task.kind,id:task.id});message.textContent='Nova tentativa na fila.';await renderDetailsNow();await refresh();}
     catch(error){message.textContent=error.message;retry.disabled=false;}
    });
    box.append(retry);
   }
   output.append(box);
  }
  if(!output.children.length)output.append(el('p',data.engine_online===false?'Motor não confirmado. Aguarde a reconexão para verificar os cortes.':Number(data.queued||0)>0?data.queued+' corte(s) na fila da VPS.':'Nenhum corte pendente ou falha recente neste motor.','help'));
  if(!message.textContent||message.dataset.error==='yes')message.textContent='As novas tentativas não publicam nada.';
  message.dataset.error='';
 }catch(error){message.dataset.error='yes';message.textContent=error.message;}
 finally{renderItemsBusy=false;reload.disabled=false;}
}
by('clipRenderDetails')?.addEventListener('toggle',()=>{if(by('clipRenderDetails').open)renderDetailsNow();});
by('clipRenderRefresh')?.addEventListener('click',renderDetailsNow);
by('clipQueueOpen')?.addEventListener('click',()=>{
 if(st.snapshot?.execution_origin==='vps'){
  by('clipRenderProgress')?.scrollIntoView({block:'start'});refresh();return;
 }
 tab('monitor');const panel=by('clipRenderDetails');panel.open=true;panel.scrollIntoView({block:'start'});renderDetailsNow();
});
setInterval(()=>{if(st.authed&&!document.hidden&&st.tab==='monitor'&&by('clipRenderDetails')?.open)renderDetailsNow();},16000);

function sizeForStorage(raw){
 const size=Number(raw);
 if(raw===null||raw===undefined||!Number.isFinite(size)||size<0)return '—';
 const units=['B','KB','MB','GB','TB'];
 let i=0,x=size;while(x>=1024&&i<units.length-1){x/=1024;i++;}
 return x.toLocaleString('pt-BR',{maximumFractionDigits:i?1:0})+' '+units[i];
}
function cleanupReportText(r, date=false){
 if(!r||!Number.isSafeInteger(r.removed_segments))return '';
 const prefix=date&&r.finished_at?'Última limpeza ('+new Date(r.finished_at*1000).toLocaleString('pt-BR')+'): ':'';
 const n=r.removed_segments;
 const total=n?n.toLocaleString('pt-BR')+' trechos apagados · '+sizeForStorage(r.freed_bytes)+' liberados.':'Nenhum trecho antigo foi apagado.';
 const pinned=Number.isSafeInteger(r.protected_segments)&&r.protected_segments>0?' '+r.protected_segments.toLocaleString('pt-BR')+' trechos antigos ficaram protegidos por cortes, transferências ou continuidade.':'';
 const details=Array.isArray(r.sessions)?r.sessions.filter(s=>s.old_segments||s.removed_segments).map(s=>s.label+': '+s.removed_segments+' apagados, '+s.protected_segments+' protegidos.').join(' '):'';
 const warnings=Array.isArray(r.warnings)?r.warnings.filter(x=>typeof x==='string'&&x.trim()).join(' '):'';
 return [prefix+total+pinned,details,warnings].filter(Boolean).join(' ');
}
async function showStoragePreview(){
 const root=by('clipStorageMetrics'), items=by('clipStorageSessions'), msg=by('clipStorageStatus'), button=by('clipStorageRefresh');
 if(button.disabled)return;
 button.disabled=true;msg.textContent='Calculando espaço e conferindo quais gravações ainda são usadas…';
 try{
  const result=await api('/api/storage-preview'), totals=result.totals||{}, disk=result.disk||{}, cleanup=result.cleanup||{};
  const ram=result.ram||{};
  button.dataset.origin=result.origin||'local';
  const rows=result.origin==='vps'?[['RAM disponível na VPS',sizeForStorage(ram.available_bytes)],['RAM em uso',sizeForStorage(ram.used_bytes)],['Disco da VPS ocupado',sizeForStorage(disk.used_bytes)+(Number.isFinite(disk.used_percent)?' ('+disk.used_percent+'%)':'')],['Disco da VPS livre',sizeForStorage(disk.free_bytes)]]:[];
  rows.push(['Clipes prontos',sizeForStorage(totals.ready_bytes)],['Versões reeditadas',sizeForStorage(totals.edits_bytes)],
   ['Gravações brutas',sizeForStorage(totals.raw_bytes)],['Processamento remoto',sizeForStorage(totals.remote_bytes)],
   ['Espaço livre',sizeForStorage(disk.free_bytes)],['Prévia de espaço liberável',result.complete===true?sizeForStorage(cleanup.eligible_bytes):'Não confirmado']);
  by('clipStorageCleanup').hidden=result.origin==='vps'&&result.manual_cleanup_supported!==true;
  const last=by('clipStorageCleanupStatus');
  if(result.last_cleanup&&last&&!by('clipStorageCleanup').disabled)last.textContent=cleanupReportText(result.last_cleanup,true);
  root.replaceChildren(...rows.map(([key,value])=>{const elmt=el('div',null,'resource-metric');elmt.append(el('span',key),el('strong',value));return elmt;}));
  items.replaceChildren();
  for(const session of result.sessions||[]){
   const row=el('article',null,'management-row');
   const count=Number(session.reedit_count)||0;
   const label=session.protected?'Protegida':session.cleanup_candidate?'Pode entrar na limpeza':'Não confirmada para limpeza';
   row.append(el('strong',session.label||'Gravação'),el('span',sizeForStorage(session.raw_bytes)+' · '+label,'help'));
   if(count)row.append(el('p',count===1?'Esta gravação ainda permite reeditar 1 clipe.':'Esta gravação ainda permite reeditar '+count+' clipes.','help'));
   if(Array.isArray(session.reasons)&&session.reasons.length)row.append(el('p',session.reasons.join(' · '),'help'));
   if(result.origin==='vps' && result.raw_block_selection_supported===true && ['DONE','STOPPED'].includes(session.state) && session.raw_bytes>0 && /^[a-f0-9]{32}$/.test(session.job_id||'')){
     const path='/api/storage-raw/'+session.job_id;
     const rowStatus=el('p','','help');rowStatus.setAttribute('role','status');rowStatus.hidden=true;
     const options=el('div',null,'management-row');options.hidden=true;
     const explain=(message)=>{rowStatus.textContent=message;rowStatus.hidden=!message;};
     const integer=(n)=>Number.isSafeInteger(n)&&n>=0;
     const valid=(x)=>integer(x.segments)&&integer(x.bytes)&&/^[a-f0-9]{64}$/.test(x.revision||'');
     const term=(n)=>Math.floor(n/60)+'min '+String(Math.floor(n%60)).padStart(2,'0')+'s';
     const load=actionButton('trash',result.raw_whole_ended_supported===true?'Ver opções de exclusão':'Escolher blocos antigos','btn danger',async()=>{
       load.disabled=true; options.hidden=true; options.replaceChildren();
       explain('Conferindo os blocos da gravação na VPS…');
       try{
         const preview=await api(path,'GET',undefined,125000);
         if(!valid(preview)||preview.job_id!==session.job_id||!integer(preview.preserved_blocks)||!integer(preview.skipped_segments)||!Array.isArray(preview.blocks)||preview.blocks.length>32)throw new Error('A VPS não confirmou a gravação.');
         const preserved='Os '+preview.preserved_blocks+' blocos mais recentes e os clipes prontos ficam.';
         const skipped=preview.skipped_segments?' '+preview.skipped_segments+' trechos antigos protegidos ou não confirmados ficam de fora.':'';
         const full=result.raw_whole_ended_supported===true?preview.whole:null;
         if(full&&(!valid(full)||!integer(full.freeable_bytes)||!integer(full.shared_segments)||full.freeable_bytes>full.bytes))throw new Error('A VPS não confirmou o bruto completo.');
         const fullAvailable=!!(full&&full.segments>0);
         if(!preview.segments&&!fullAvailable){explain('Não há trechos disponíveis nesta prévia. '+preserved+skipped);return;}
         if((preview.segments>0&&!preview.blocks.length)||preview.blocks.some(x=>!valid(x)||!integer(x.number)||!Number.isFinite(x.start_seconds)||!Number.isFinite(x.end_seconds)||!integer(x.reedit_count)))throw new Error('A VPS não confirmou a lista de blocos.');
         const partialInfo=fullAvailable?'A gravação encerrou. Você pode apagar todo o bruto ou escolher blocos antigos. ':preserved;
         explain(partialInfo+skipped); options.hidden=false;
         let busy=false;
         const buttons=[];
         const addChoice=(choice,title,isAll=false,isWhole=false)=>{
           const button=actionButton('trash',title,'btn danger',async()=>{
             if(busy)return;
             busy=true;load.disabled=true;buttons.forEach(b=>{b.disabled=true;});
             try {
               const scope=isWhole?'toda a gravação bruta':isAll?'todos os trechos antigos disponíveis':'o bruto disponível do bloco '+choice.number;
               const safety=isWhole?'Inclui os três últimos blocos. Os clipes prontos ficam, mas não será possível recuperar cortes pendentes desses trechos. '+(choice.shared_segments?'Há arquivos compartilhados: apagar desta gravação não apaga as outras cópias. ':''):preserved;
               const question='Apagar '+scope+' de '+(session.label||'esta gravação')+' ('+sizeForStorage(choice.bytes)+')? '+safety+' Os trechos apagados não poderão ser usados para reeditar ou gerar novos cortes.';
               if(!await appConfirm('Apagar apenas o bruto?',question,'Apagar bruto',true,'trash')){explain('Exclusão cancelada. Nada foi apagado. '+partialInfo+skipped);return;}
               explain('Apagando somente os trechos brutos selecionados…');
               const done=await api(path,'POST',{confirm:true,revision:choice.revision},125000);
               if(typeof done.complete!=='boolean'||!integer(done.freed_bytes))throw new Error('A VPS não confirmou o resultado. Atualize a prévia antes de tentar de novo.');
               await showStoragePreview();
               msg.textContent=(done.complete?'Bruto selecionado apagado. ':'A exclusão foi parcial. ')+'Espaço removido: '+sizeForStorage(done.freed_bytes)+'.';
               notify(msg.textContent,!done.complete);
             }catch(error){options.hidden=true;explain(error.message||'Resultado não confirmado. Confira os blocos de novo antes de repetir.');}
             finally{busy=false;load.disabled=false;buttons.forEach(b=>{b.disabled=false;});}
           });
           buttons.push(button);options.append(button);
         };
         if(fullAvailable){
           options.append(el('span','Bruto completo · '+sizeForStorage(full.bytes)+' · estimativa de espaço liberável: '+sizeForStorage(full.freeable_bytes),'help'));
           addChoice(full,'Apagar toda a gravação bruta',true,true);
         }
         for(const block of preview.blocks){
           options.append(el('span','Bloco '+block.number+' · '+term(block.start_seconds)+' a '+term(block.end_seconds)+' · '+sizeForStorage(block.bytes)+(block.reedit_count?' · bruto usado em '+block.reedit_count+' clipe(s)':''),'help'));
           addChoice(block,'Apagar bruto do bloco '+block.number);
         }
         if(preview.blocks.length>1)addChoice(preview,'Apagar todos os blocos disponíveis',true);
       }catch(error){explain(error.message||'Não foi possível confirmar os blocos. Nada foi apagado.');}
       finally{load.disabled=false;}
     });
     row.append(load,rowStatus,options);
   }else if(result.origin==='vps' && result.raw_session_purge_supported===true && result.raw_block_selection_supported!==true && ['DONE','STOPPED'].includes(session.state)){
     row.append(el('p','A exclusão manual fica indisponível até a VPS confirmar a proteção dos últimos três blocos.','help'));
   }
   items.append(row);
  }
  if(!items.children.length)items.append(el('p','Não encontrei gravações brutas na consulta.','help'));
  msg.textContent=(result.warning?result.warning+' ':'')+'É só uma prévia. Nenhum arquivo foi alterado.';
 }catch(error){msg.textContent=error.message;}
 finally{button.disabled=false;}
}
async function runStorageCleanup(){
 const button=by('clipStorageCleanup'), msg=by('clipStorageCleanupStatus');
 if(button.disabled)return;
 button.disabled=true;
 try{
  const agreed=await appConfirm(
   'Apagar blocos antigos?',
   by('clipStorageRefresh').dataset.origin==='vps' ? 'A VPS segura a fila, espera a edição atual terminar, pausa as gravações, limpa só blocos antigos verificáveis e retoma as lives que estavam ativas. Pode haver uma interrupção na gravação. Os clipes salvos e os 3 blocos mais recentes ficam protegidos.' : 'O CortaLive pausa as gravações e cancela as edições em andamento. A limpeza é permanente e mantém os 3 blocos mais recentes de cada live e os clipes salvos.',
   'Apagar blocos antigos',true,'trash');
  if(!agreed)return;
  msg.textContent='Pausando as lives e aguardando a confirmação dos motores para limpar…';
  const result=await api('/api/storage-cleanup','POST',{confirm:true},125000);
  if(!Number.isSafeInteger(result.removed_segments)||result.removed_segments<0||
     !Number.isSafeInteger(result.freed_bytes)||result.freed_bytes<0||result.preserved_blocks!==3){
   throw new Error('O motor não confirmou o resultado. Atualize a prévia antes de repetir.');
  }
  msg.textContent=cleanupReportText(result);
  showStoragePreview();
 }catch(error){
  msg.textContent=error.message||'Não foi possível confirmar a limpeza.';
 }finally{
  button.disabled=false;
 }
}
by('clipStorageCleanup')?.addEventListener('click',runStorageCleanup);
by('clipStorageRefresh')?.addEventListener('click',showStoragePreview);
by('clipStorageOpen')?.addEventListener('click',()=>{
 tab('settings');const storage=by('settings-storage');if(storage)storage.open=true;by('clipStoragePanel').scrollIntoView({block:'start'});showStoragePreview();
});

by('clipPlayerStudio').onclick=()=>{if(st.currentClip)window.CortaLiveStudio?.from(st.currentClip);};

;(()=>{
 const statusEl=by('kickConnectStatus'), start=by('kickConnectStart'), leave=by('kickConnectDisconnect');
 if(!statusEl||!start||!leave||location.origin!=='http://127.0.0.1:8766')return;
 async function refreshKick(){
  try{
   const r=await api('/api/kick/oauth/status');
   const capable=typeof window.CortaLiveAndroid?.openKickAuthorization==='function';
   start.disabled=!r.configured||!capable;
   leave.hidden=!r.connected;
   statusEl.textContent=r.connected?'Conectado como '+r.name:r.error||(!r.configured?'Configure o cadastro de teste no Redmi.':!capable?'Instale a versão de teste do CortaLive para conectar.':'Nenhuma conta conectada.');
  }catch(_){statusEl.textContent='Não foi possível consultar o login da Kick.';start.disabled=true;}
 }
 window.CortaLiveKickRefresh=refreshKick;
 start.addEventListener('click',async()=>{
  start.disabled=true;
  try{
   const r=await api('/api/kick/oauth/start','POST',{});
   const u=new URL(r.url);
   if(u.origin!=='https://id.kick.com'||u.pathname!=='/oauth/authorize'||!window.CortaLiveAndroid.openKickAuthorization(u.href))throw new Error('Não foi possível abrir a autorização oficial da Kick.');
   statusEl.textContent='Autorize na página da Kick e feche a aba pra voltar.';
  }catch(e){statusEl.textContent=e.message;start.disabled=false;}
 });
 leave.addEventListener('click',async()=>{
  try{await api('/api/kick/oauth/disconnect','POST',{});await refreshKick();}
  catch(e){statusEl.textContent=e.message;}
 });
 by('tab-settings')?.addEventListener('click',(e)=>{if(e.target.id==='kickConnectRefresh')refreshKick();});
 window.addEventListener('focus',()=>{if(st.authed&&st.tab==='settings')refreshKick();});
 document.addEventListener('visibilitychange',()=>{if(!document.hidden&&st.authed&&st.tab==='settings')refreshKick();});
 let initTry=0;
 const timer=setInterval(()=>{if(st.authed){clearInterval(timer);refreshKick();}else if(++initTry>=120)clearInterval(timer);},1500);
})();


by('kickPopularRefresh')?.addEventListener('click',()=>loadKickPopular(true));

by('kickFindForm')?.addEventListener('submit',findKickChannel);
