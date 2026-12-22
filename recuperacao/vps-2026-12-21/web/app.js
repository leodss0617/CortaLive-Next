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
  if(options.kind==='tools')options.build(body);
  if(['copy','tools'].includes(options.kind)){actions.append(cancel)}else actions.append(cancel,save);
  panel.append(head,title,desc,body,actions);root.replaceChildren(panel);root.classList.remove('hidden');root.setAttribute('aria-hidden','false');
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
  const items=Array.from(activeAppDialog.root.querySelectorAll('button:not([disabled]),input:not([disabled]),textarea,select,a[href]'));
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
async function api(path,method='GET',data){
 const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),method==='GET'?12000:30000);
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
const TAB_NAMES=['monitor','live','clips','channels','cloud','sent','settings'];
function tab(name){if(!TAB_NAMES.includes(name))name='monitor';st.tab=name;try{sessionStorage.setItem('cortalive.activeTab',name)}catch(e){}document.querySelectorAll('[data-menu-tab]').forEach(b=>{const active=b.dataset.menuTab===name;b.classList.toggle('selected',active);if(active)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current')});document.querySelectorAll('.tabpage').forEach(t=>t.classList.toggle('hidden',t.id!=='tab-'+name));if(name==='live')renderPreviews(st.snapshot||{jobs:[]});if(name==='channels')renderChannels(st.snapshot||{channels:[]});if(name!=='publisher')closePublisherReview();if(['publisher','sent'].includes(name)){pubRenderRows();loadPublisher();}if(name==='settings')loadGeminiSettings();}
function openDrawer(){if(st.drawerOpen)return;const drawer=by('sideDrawer'),backdrop=by('menuBackdrop');st.drawerOpen=true;drawer.classList.remove('hidden');backdrop.classList.remove('hidden');drawer.setAttribute('aria-hidden','false');backdrop.setAttribute('aria-hidden','false');by('menuButton').setAttribute('aria-expanded','true');document.body.classList.add('drawer-open');if(!st.drawerHistory){history.pushState({cortaLiveDrawer:true},'','#menu');st.drawerHistory=true}by('menuClose').focus({preventScroll:true})}
function closeDrawer(fromHistory=false){if(!st.drawerOpen)return;st.drawerOpen=false;by('sideDrawer').classList.add('hidden');by('menuBackdrop').classList.add('hidden');by('sideDrawer').setAttribute('aria-hidden','true');by('menuBackdrop').setAttribute('aria-hidden','true');by('menuButton').setAttribute('aria-expanded','false');document.body.classList.remove('drawer-open');by('menuButton').focus({preventScroll:true});if(st.drawerHistory&&!fromHistory){st.drawerHistory=false;history.back()}else st.drawerHistory=false}
by('menuButton').addEventListener('click',()=>st.drawerOpen?closeDrawer():openDrawer());by('menuClose').addEventListener('click',()=>closeDrawer());by('menuBackdrop').addEventListener('click',e=>{if(e.target===by('menuBackdrop'))closeDrawer()});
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
let pubLoading=false,pubPaused=null,pubReviewVersion=0,pubRows=[],pubSignature='';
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
function pubCanSchedule(row){return pubPending(row)&&row.audio_ready===true}
function pubFilterRows(rows,filter,streamer){
 return rows.filter(r=>(!streamer||r.source_name===streamer)&&
  (filter==='all'||(filter==='review'&&pubCanSchedule(r))||
   (filter==='analysis'&&pubPending(r)&&['PENDING','RUNNING','DEFERRED','RETRY'].includes(r.analysis_state))||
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
function pubPreviewButton(row){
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
function pubRenderRows(){
 const sent=st.tab==='sent';
 const list=by(sent?'sentList':'publisherList'),filter=sent?'all':by('publisherFilter').value,streamer=sent?'':by('publisherStreamer').value;
 const pool=pubRows.filter(r=>sent?['PUBLISHED','DRAFT'].includes(r.state):!['PUBLISHED','DRAFT'].includes(r.state));
 const rows=pubFilterRows(pool,filter,streamer);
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
 by(sent?'sentVisibleCount':'publisherVisibleCount').textContent=rows.length+' de '+pool.length+' clipes carregados';
 for(const row of rows){
   const card=el('article',null,'cloud-panel publisher-card');
   card.style.cssText='padding:12px;margin:0;display:flex;flex-direction:column;gap:8px';
   const body=el('div');body.style.cssText='display:flex;align-items:flex-start;gap:10px';
   body.append(pubPreviewButton(row));
   const info=el('div');info.style.cssText='min-width:0;flex:1;display:flex;flex-direction:column;gap:5px';
   const heading=el('div');heading.style.cssText='display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap';
   const seconds=Math.round(Number(row.duration)||0);
   heading.append(el('strong',row.source_name||'Clipe'),el('small',Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0')+' · '+Number(row.score).toFixed(1)+' pts'));
   const platform=clipPlatformName(row);if(platform!=='Plataforma desconhecida')info.append(el('small',platform,'clip-platform'));
   const description=el('p',(!row.series_title&&(row.context==='transcript_only'||row.context==='missing'))?((row.fallback_caption||'').split('\n')[0]+' · '+pubAnalysisLabel(row)):row.caption);
   description.style.cssText='margin:0;white-space:pre-line;overflow-wrap:anywhere;font-size:.9em;line-height:1.4;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:3;overflow:hidden';
   const state=el('small',pubPending(row)?(pubCanSchedule(row)?(row.analysis_state==='MANUAL'?'Descrição requer revisão':'Pronto para revisão'):''):(PUB_STATES[row.state]||row.state));state.style.color=row.state==='PUBLISHED'?'#10d6a2':'#a6c5d5';
   info.append(heading,description);if(state.textContent)info.append(state);body.append(info);card.append(body);if(pubPending(row))card.append(pubProgress(row));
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
   if(!['HOLD','SUBMITTED'].includes(row.state))actions.append(actionButton('trash',sent?'Excluir do celular':'Excluir clipe','btn danger',async()=>{await deleteLocalClip(row.id,sent)}));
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
async function deleteLocalClip(id,sent=false){
 if(!await appConfirm(sent?'Excluir do celular?':'Excluir clipe?',sent?'O arquivo local e este item do histórico serão removidos. O vídeo no TikTok será mantido.':'O clipe e as cópias gerenciadas serão excluídos do celular e dos motores. Se o Android pedir autorização, confirme. Vídeos já publicados no TikTok serão mantidos.','Excluir',true,'trash'))return false;
 try{
  const deletion=await api('/api/clips/'+encodeURIComponent(id)+'/delete','POST',{});
  let managedCopiesRemoved=deletion.managed_gallery_copy_removed!==false;
  try{if(window.CortaLiveAndroid?.deleteManagedCopies){const androidRemoved=window.CortaLiveAndroid.deleteManagedCopies(id)!==false;managedCopiesRemoved=managedCopiesRemoved&&androidRemoved}}catch(e){managedCopiesRemoved=false}
  pubThumbs.delete(id);pubRows=pubRows.filter(r=>r.id!==id);pubSignature='';st.clipFingerprint='';
  if(['publisher','sent'].includes(st.tab)){closePublisherReview();pubRenderRows();await loadPublisher()}
  await refresh();const remotePending=deletion.remote_delete_state!=='DONE';const copyMessage=managedCopiesRemoved?'Cópias sem registro não foram alteradas.':'Uma cópia gerenciada foi preservada; confirme a autorização do Android para removê-la.';notify((remotePending?'Arquivo local excluído; exclusão na VPS pendente de sincronização. ':'Exclusão local e remota concluída. ')+copyMessage);return true;
 }catch(e){notify(e.message,true);return false}
}
async function loadPublisher(){
 if(pubLoading)return;pubLoading=true;
 try{
  const d=await pubApi('/api/publisher/status');
  pubPaused=d.paused;by('publisherNotice').textContent=(pubPaused?'Envios pausados':'Envios habilitados')+' · '+(PUB_SERVICE[d.context_service]||'Estado da análise indisponível');
  const c=d.counts||{};
  publisherMetrics(c);
  actionLabel(by('publisherPause'),pubPaused?'play':'pause',pubPaused?'Retomar envios aprovados':'Pausar envios');by('publisherPause').disabled=false;
  pubRows=Array.isArray(d.clips)?d.clips:[];pubUpdateStreamers();pubRenderRows();
 }catch(e){by('publisherNotice').textContent=e.message;by('publisherPause').disabled=true;by('publisherList').replaceChildren();by('sentList').replaceChildren(el('p',e.message,'empty'));pubRows=[];pubSignature='';by('publisherCounts').textContent='';closePublisherReview()}
 finally{pubLoading=false}
}
async function openPublisherReview(row){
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
   if(!privacy.value){notify('Escolha a visibilidade.',true);privacy.focus();return}
   submit.disabled=true;
   try{
    // The explicitly labelled publish button is the user's per-video confirmation.
    const confirmed=true;
    await pubApi('/api/publisher/'+encodeURIComponent(row.id)+'/enqueue','POST',{account:opts.account,caption:caption.value,delivery_mode:mode.value,privacy:privacy.value,reviewed:confirmed,rights:confirmed,noncommercial:confirmed,music_confirmed:confirmed,consent:confirmed,...Object.fromEntries(Object.entries(interactions).map(([k,v])=>[k,v.checked]))});
    const draft=mode.value==='draft';closePublisherReview();notify(draft?'Rascunho autorizado e colocado na fila. A descrição fica disponível para copiar.':'Vídeo autorizado. Envio em fila, com intervalo mínimo de 60 minutos.');await loadPublisher()
   }catch(e){notify(e.message,true);submit.disabled=false}
  });
  mode.addEventListener('change',()=>{const draft=mode.value==='draft';submit.textContent=draft?'Autorizar envio do rascunho':'Autorizar e agendar';modeHelp.textContent=draft?'O vídeo será enviado à caixa de entrada. Copie a descrição pronta e escolha a visibilidade e interações finais no TikTok.':'O vídeo será publicado pelo Zernio quando chegar a vez na fila.';declaration.textContent=(draft?'Ao tocar em Autorizar envio do rascunho':'Ao tocar em Autorizar e agendar')+', confirmo que revisei o vídeo inteiro, possuo os direitos de imagem, áudio e conteúdo, que não é publicidade nem promoção comercial, aceito a política musical e autorizo este envio pelo Zernio.';});
  root.append(submit,btn('Cancelar','btn',closePublisherReview));root.scrollIntoView({block:'start'});
 }catch(e){if(version===pubReviewVersion)root.replaceChildren(el('p',e.message),btn('Fechar','btn',closePublisherReview))}
}
by('publisherFilter').addEventListener('change',pubRenderRows);
by('publisherStreamer').addEventListener('change',pubRenderRows);
by('publisherRefresh').addEventListener('click',loadPublisher);
by('sentRefresh').addEventListener('click',loadPublisher);
by('publisherPause').addEventListener('click',async()=>{
 if(pubPaused===null)return;const desired=!pubPaused;
 if(!desired&&!await appConfirm('Retomar envios?','Os vídeos já aprovados voltarão a ser enviados conforme a fila e as autorizações existentes.','Retomar',false,'send'))return;
 by('publisherPause').disabled=true;
 try{await pubApi('/api/publisher/pause','POST',{paused:desired});await loadPublisher()}catch(e){notify(e.message,true);by('publisherPause').disabled=false}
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
function captureVisible(c){return st.showOldClips||c.capture_accepted===1||c.capture_accepted===true||Number(c.score)>85}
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
function renderJobs(data){const progress=by('renderProgress');
if(progress){
 const info=data.render||{},task=info.current||{},remote=info.remote||{},queued=Number(info.queued)||0;
 progress.replaceChildren();
 if(task.kind){
   const label=task.kind==='manual'?'Sua marcação':task.kind==='auto'?'Corte automático':'Edição';
   const stage=task.cancel_requested?'Cancelando…':Number(task.progress)>0?Math.min(99,Math.round(task.progress))+'% · '+(task.note||'Preparando'):(task.note||'Preparando');
   const row=el('div',null,'render-progress-row');row.append(el('span','🎬 Local · '+label+' em edição · '+stage));addRenderCancel(row,task);progress.append(row);
 }else if(queued){
   progress.append(el('div','🎬 '+queued+' edição(ões) aguardando · Preparando','render-progress-label'));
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

async function openLandscape(holder, embed){
 if(!embed){notify('O player desta plataforma não permite visualização incorporada. Abra na plataforma.',true);return;}
 if(!holder.querySelector('iframe')){
   holder.replaceChildren();
   const iframe=el('iframe');
   iframe.setAttribute('title','Live em paisagem');
   iframe.setAttribute('allow','autoplay; encrypted-media; picture-in-picture; fullscreen');
   iframe.setAttribute('allowfullscreen','true');
   iframe.referrerPolicy='strict-origin-when-cross-origin';
   iframe.src=embed;
   holder.append(iframe);
 }
 const card=holder.closest('.livecard')||holder;
 document.body.classList.add('landscape-mode');
 try{if(window.CortaLiveAndroid?.setLandscape)window.CortaLiveAndroid.setLandscape(true);}catch(e){}
 try{if(card.requestFullscreen)await card.requestFullscreen();}catch(e){}
 try{if(screen.orientation?.lock)await screen.orientation.lock('landscape');}catch(e){}
}
function exitLandscape(){
 document.body.classList.remove('landscape-mode');
 try{if(window.CortaLiveAndroid?.setLandscape)window.CortaLiveAndroid.setLandscape(false);}catch(e){}
 try{if(screen.orientation?.unlock)screen.orientation.unlock();}catch(e){}
}
document.addEventListener('fullscreenchange',()=>{if(!document.fullscreenElement)exitLandscape();});

function renderPreviews(data){const jobs=(data.jobs||[]).filter(j=>j.state==='PAUSED'||(j.state!=='QUEUED'&&ACTIVE.includes(j.state))).slice(0,3);const sig=JSON.stringify(jobs.map(j=>[j.id,j.platform,j.url,j.state,j.seconds]));
// Keep iframes alive across 5-second status polling. Mutate only the labels and buttons.
const root=by('livegrid');const existing=Array.from(root.querySelectorAll('[data-live-job]')).map(x=>x.dataset.liveJob);const ids=jobs.map(j=>j.id);
if(existing.join('|')!==ids.join('|')){root.replaceChildren();if(!jobs.length){root.append(el('div','Inicie uma transmissão em Monitorar para assisti-la aqui.','empty'));return}
for(const j of jobs){const c=el('article',null,'livecard');c.dataset.liveJob=j.id;const head=el('div',null,'livehead');head.append(el('strong',compactName(j.url)));head.append(el('span',STATUS[j.state]||j.state,'state '+j.state));c.append(head);const holder=el('div',null,'liveplayer');holder.id='player-'+j.id;const initial=el('div','Toque em “Assistir aqui” para abrir o player.','player-empty');holder.append(initial);c.append(holder);
const actions=el('div',null,'player-actions action-grid'),embed=liveEmbed(j);
const play=actionButton('play','Assistir aqui','btn',()=>{if(!embed){notify('Esta plataforma não disponibilizou player incorporável; abra a live na plataforma.',true);return}holder.replaceChildren();let iframe=el('iframe');iframe.setAttribute('title','Live de '+compactName(j.url));iframe.setAttribute('allow','autoplay; encrypted-media; picture-in-picture; fullscreen');iframe.setAttribute('allowfullscreen','true');iframe.referrerPolicy='strict-origin-when-cross-origin';iframe.src=embed;holder.append(iframe);st.openedPreviews.add(j.id)});
play.disabled=!embed;actions.append(play);actions.append(actionButton('expand','Paisagem / HD','btn',()=>openLandscape(holder,embed)));
const external=actionLabel(el('a',null,'btn'),'external','Abrir na plataforma');external.href=j.url;external.target='_blank';external.rel='noopener noreferrer';actions.append(external);
const markbtn=actionButton('mark','Marcar 1:30','btn marker',()=>mark(j));markbtn.dataset.markJob=j.id;actions.append(markbtn);const monitorToggle=actionButton('pause','Pausar','btn',()=>{});monitorToggle.dataset.monitorToggle=j.id;actions.append(monitorToggle);c.append(actions);
const meta=el('div','Recebendo os blocos de vídeo…','live-meta');meta.dataset.progress=j.id;c.append(meta);if(!embed)c.append(el('p','Prévia incorporada indisponível para este link. O monitoramento e as marcações continuam disponíveis.','jobdesc'));root.append(c)
}}
for(const j of jobs){const box=root.querySelector('[data-live-job="'+j.id+'"]');if(!box)continue;const badge=box.querySelector('.livehead .state');if(badge){badge.textContent=j.state==='CAPTURING'?'● Gravando':(STATUS[j.state]||j.state);badge.className='state '+j.state}const meta=box.querySelector('[data-progress]');if(meta)meta.textContent=(STATUS[j.state]||j.state)+' · '+fmt(j.seconds)+' capturados'+(j.last_block_at?' · Último bloco: '+new Date(j.last_block_at*1000).toLocaleTimeString():'');const marker=box.querySelector('[data-mark-job]');if(marker)marker.disabled=!canMark(j);const toggle=box.querySelector('[data-monitor-toggle]');if(toggle){toggle.hidden=!j.manual;toggle.disabled=!j.manual;actionLabel(toggle,j.state==='PAUSED'?'play':'pause',j.state==='PAUSED'?'Retomar':(j.pause_requested?'Salvando pausa…':'Pausar'));toggle.disabled=!j.manual||!!j.pause_requested;toggle.onclick=async()=>{try{await api('/api/jobs/'+j.id+'/'+(j.state==='PAUSED'?'resume':'pause'),'POST',{});await refresh()}catch(e){notify(e.message,true)}}}}
}
function clipPlayerStatus(message,error=false){const status=by('clipPlayerStatus');if(status){status.textContent=message||'';status.classList.toggle('error',!!error)}}
function closeClipPlayer(fromHistory=false){
 if(!st.clipPlayerOpen)return;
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
  await appDialog({title:header,message:'Cada correção cria uma versão separada. O original e a publicação não mudam.',kind:'tools',icon:'edit',build:body=>{
   const message=el('p','','help');message.setAttribute('role','status');message.setAttribute('aria-live','polite');
   const list=el('div',null,'edit-versions');
   let sending=false,loading=false;
   const busy=()=>data.edits.some(e=>!isAutoEdit(e.mode)&&['pending','rendering'].includes(e.state));
   const variation=choiceField((data.variation_modes||[]).filter(isVariation).map(mode=>[mode,VARIATION_LABELS[mode]]),(data.variation_modes||[])[0]||'','Tipo de variação');
   const makeVariation=actionButton('edit','Gerar 1 variação','btn primary',()=>queueEdit(variation.value));
   const variationNote=el('p','','help');
   const progressNote=el('p','','help');
   progressNote.setAttribute('role','status');
   progressNote.setAttribute('aria-live','polite');
   const frame=choiceField(EDIT_LAYOUTS,'content','Novo enquadramento');
   const addTime=choiceField(EDIT_ENDINGS.filter(([mode])=>data.edit_extensions?.includes(mode)),(data.edit_extensions||[])[0]||'','Quanto acrescentar ao final');
   const add=actionButton('edit','Gerar versão com final maior','btn primary',()=>queueEdit(addTime.value));
   const reframe=actionButton('edit','Gerar versão reenquadrada','btn primary',()=>queueEdit(frame.value));
   const frameNote=el('p','Escolha como a imagem deve aparecer na versão corrigida.','help');
   const tailNote=el('p','','help');
   const updated=actionButton('refresh','Atualizar versões','btn',()=>reload(true));
   async function queueEdit(mode){
    if(sending||busy()||!data.original_available||!mode)return;
    sending=true;controls();
    try{
     const {id}=await api(base+'/edit','POST',{mode});
     if(stopped)return;
     if(id&&!data.edits.some(edit=>edit.id===id))data.edits.unshift({id,mode,state:'pending',remaining_percent:100});
     message.textContent='Pedido recebido. O clipe principal e a publicação não mudaram.';
     await reload(false);
    }catch(e){message.textContent=e.message;}
    finally{sending=false;controls();}
   }
   function controls(){
    makeVariation.disabled=variation.disabled=sending||busy()||!data.original_available||!variation.options.length;
    variationNote.textContent=data.original_available?'Apenas o tipo escolhido será gerado.':'A gravação original não está mais disponível para criar uma variação.';
    const active=data.edits.find(e=>!isAutoEdit(e.mode)&&['pending','rendering'].includes(e.state));
    const remaining=active?.remaining_percent;
    const report=active?(active.state==='pending'?'Na fila · faltam 100%':Number.isInteger(remaining)?(active.phase||'Editando')+' · faltam '+remaining+'%':'Editando · aguardando medição'):'';
    if(progressNote.textContent!==report)progressNote.textContent=report;
    frame.disabled=reframe.disabled=sending||busy()||!data.original_available;
    addTime.disabled=add.disabled=sending||busy()||!data.original_available||!addTime.options.length;
    tailNote.textContent=!data.original_available?'A gravação original não está mais disponível.':!Array.isArray(data.edit_extensions)?'Atualize o motor para liberar o ajuste de final.':!addTime.options.length?'Não há pelo menos 10 segundos contínuos de gravação depois deste corte.':'Só serão usados trechos da gravação original que ainda estiverem disponíveis.';
    frameNote.textContent=data.original_available?'Escolha como a imagem deve aparecer na versão corrigida.':'A gravação original não está disponível para reenquadrar.';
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
     const value=addTime.value;data=next;
     const enabled=EDIT_ENDINGS.filter(([mode])=>data.edit_extensions?.includes(mode));
     if(enabled.map(x=>x[0]).join(',')!==Array.from(addTime.options,o=>o.value).join(',')){
      addTime.replaceChildren(...enabled.map(([mode,label])=>{const option=el('option',label);option.value=mode;return option;}));
      if(enabled.some(x=>x[0]===value))addTime.value=value;
     }
     versions();controls();
     if(tell)message.textContent='Versões atualizadas.';
    }catch(e){if(tell)message.textContent=e.message;}
    finally{loading=false;updated.disabled=false;}
   }
   const framePanel=el('section',null,'edit-quick-panel');
   framePanel.append(el('strong','Enquadrou errado'),frameNote,frame,reframe);
   const endPanel=el('section',null,'edit-quick-panel');
   endPanel.append(el('strong','Cortou antes da hora'),tailNote,addTime,add);
   const variationPanel=el('section',null,'edit-quick-panel');
   if(variation.options.length)variationPanel.append(el('strong','Variação sob pedido'),variationNote,variation,makeVariation,progressNote);
   if(section==='end')body.append(endPanel,framePanel);
   else if(section==='frame')body.append(framePanel,endPanel);
   else if(variation.options.length)body.append(variationPanel,framePanel,endPanel);
   else body.append(framePanel,endPanel);
   if(section!=='all'&&variation.options.length)body.append(variationPanel);
   body.append(message,el('strong','Versões para comparar'),el('p','Feche este painel para voltar ao clipe original.','help'),updated,list);
   const rating=el('details',null,'edit-quick-rating');
   rating.append(el('summary','Avaliar este clipe'));
   const moment=choiceField([[0,'Sem avaliação'],[1,'Bom momento'],[-1,'Momento ruim']],data.feedback.moment,'Qualidade do momento');
   const layout=choiceField([['','Sem preferência'],...EDIT_LAYOUTS],data.feedback.layout,'Layout preferido');
   const save=actionButton('check','Salvar avaliação','btn',async()=>{
    save.disabled=true;try{await api(base+'/feedback','POST',{moment:Number(moment.value),layout:layout.value});message.textContent='Avaliação salva.';}catch(e){message.textContent=e.message;}finally{save.disabled=false;}
   });
   rating.append(moment,layout,save);body.append(rating);
   controls();versions();
   monitor=setInterval(()=>{if(busy())reload(false);},2200);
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
function syncClipPlayer(){const v=by('clipPlayerVideo');if(!v)return;by('clipPlayerTime').textContent=formatVideoTime(v.currentTime)+' / '+formatVideoTime(v.duration);by('clipPlayerSeek').value=String(v.duration?100*v.currentTime/v.duration:0)}
by('clipPlayerClose').addEventListener('click',()=>closeClipPlayer());
by('clipPlayer').addEventListener('click',e=>{if(e.target===by('clipPlayer'))closeClipPlayer()});
document.addEventListener('keydown',e=>{if(appDialogKeydown(e))return;if(e.key==='Escape'&&st.drawerOpen){e.preventDefault();closeDrawer()}else if(e.key==='Escape'&&st.clipPlayerOpen){e.preventDefault();closeClipPlayer()}});
window.addEventListener('popstate',()=>{if(activeAppDialog){finishAppDialog(null,true);return}if(st.drawerOpen)closeDrawer(true);if(st.clipPlayerOpen)closeClipPlayer(true)});
by('clipPlayerPlay').addEventListener('click',()=>{const v=by('clipPlayerVideo');if(v.paused){const p=v.play();if(p&&p.catch)p.catch(()=>clipPlayerStatus('Não foi possível iniciar o vídeo.',true))}else v.pause()});
by('clipPlayerBack').addEventListener('click',()=>{const v=by('clipPlayerVideo');v.currentTime=Math.max(0,(v.currentTime||0)-10)});
by('clipPlayerForward').addEventListener('click',()=>{const v=by('clipPlayerVideo');v.currentTime=Math.min(v.duration||Infinity,(v.currentTime||0)+10)});
by('clipPlayerSeek').addEventListener('input',e=>{const v=by('clipPlayerVideo');if(v.duration)v.currentTime=v.duration*Number(e.target.value)/100});
by('clipPlayerVolume').addEventListener('click',()=>{const v=by('clipPlayerVideo');v.muted=!v.muted;actionLabel(by('clipPlayerVolume'),v.muted?'mute':'volume',v.muted?'Sem som':'Som')});
for(const [id,icon,label] of [['clipPlayerFullscreen','expand','Tela cheia'],['clipPlayerShare','share','Compartilhar'],['clipPlayerDownload','download','Baixar'],['clipPlayerDelete','trash','Excluir']]){const item=by(id);if(item)actionLabel(item,icon,label)}
by('clipPlayerShare').addEventListener('click',()=>{const c=st.currentClip;if(!c)return;if(window.CortaLiveAndroid?.shareClip){try{window.CortaLiveAndroid.shareClip(c.id)}catch(e){notify('Não foi possível compartilhar o MP4.',true)}return}if(navigator.share){navigator.share({title:c.title,text:(c.source_name||'Origem não identificada')+' · CortaLive',url:location.origin+'/api/clips/'+c.id+'/video'}).catch(()=>notify('Compartilhamento cancelado ou indisponível.'))}else notify('O compartilhamento nativo não está disponível neste navegador.',true)});
by('clipPlayerDownload').addEventListener('click',()=>{const c=st.currentClip;if(!c)return;if(window.CortaLiveAndroid?.downloadClip){try{window.CortaLiveAndroid.downloadClip(c.id)}catch(e){notify('Não foi possível baixar o MP4.',true)}return}const a=el('a');a.href='/api/clips/'+c.id+'/video';a.download='CortaLive-'+c.id+'.mp4';a.click()});
by('clipPlayerDelete').addEventListener('click',async()=>{const c=st.currentClip;if(!c)return;if(await deleteLocalClip(c.id)){closeClipPlayer();st.currentClip=null;}});
by('clipPlayerFullscreen').addEventListener('click',async()=>{const box=by('clipPlayerDialog');try{if(document.fullscreenElement)await document.exitFullscreen();else if(box.requestFullscreen)await box.requestFullscreen();else if(by('clipPlayerVideo').webkitEnterFullscreen)by('clipPlayerVideo').webkitEnterFullscreen()}catch(e){clipPlayerStatus('Tela cheia indisponível neste navegador.',true)}});
const playerVideo=by('clipPlayerVideo');['loadedmetadata','durationchange','timeupdate','seeked'].forEach(name=>playerVideo.addEventListener(name,syncClipPlayer));
playerVideo.addEventListener('loadstart',()=>clipPlayerStatus('Carregando vídeo…'));
playerVideo.addEventListener('canplay',()=>clipPlayerStatus(''));
playerVideo.addEventListener('waiting',()=>clipPlayerStatus('Carregando…'));
playerVideo.addEventListener('playing',()=>clipPlayerStatus(''));
playerVideo.addEventListener('ended',()=>{const parts=st.playerStory;if(!st.clipPlayerOpen||!parts)return;const i=parts.findIndex(c=>c.id===st.currentClip?.id);if(i>=0&&i+1<parts.length)openClipPlayer(parts[i+1],null,parts)});
playerVideo.addEventListener('error',async()=>{try{const r=await fetch(playerVideo.currentSrc||playerVideo.src,{method:'GET',credentials:'same-origin',headers:{Range:'bytes=0-0'}});if(r.status===401)clipPlayerStatus('Sessão expirada. Entre novamente para assistir.',true);else if(!r.ok)clipPlayerStatus('O servidor respondeu HTTP '+r.status+' ao abrir o MP4.',true);else clipPlayerStatus('Falha ao decodificar o MP4. Tente novamente.',true)}catch(e){clipPlayerStatus('Não foi possível carregar o MP4. Verifique a conexão.',true)}});
function clipSourceName(clip){const value=String(clip.source_name||'').trim();return !value||value==='Origem não identificada'?'Origem desconhecida':value}
function clipPlatformName(clip){const value=String(clip.source_platform||'').trim().toLowerCase();return ({kick:'Kick',twitch:'Twitch',youtube:'YouTube',tiktok:'TikTok'})[value]|| (value?value[0].toUpperCase()+value.slice(1):'Plataforma desconhecida')}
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
function renderClips(data){
 if(!Array.isArray(data.clips)){showClipsUnavailable();return;}
 if(seriesView){
   if(seriesCache)paintSeries(seriesCache);
   renderSeries(data);
   return;
 }
 const pool=data.clips.filter(captureVisible);
 const clips=libraryMatches(pool);
 const sig=JSON.stringify([st.showOldClips,window.CortaLiveClipFilters?.signature(),...clips.map(c=>[c.id,c.title,c.series_title,c.suggested_title,c.duration,c.score,c.transcript?.length||0,c.source_name,c.source_platform,c.source_date,c.created,c.reedited,c.published])]);
 paintFilterCount(clips.length,pool.length,!pool.length||pool.some(c=>c.publication_known===true));
 if(sig===st.clipFingerprint)return;st.clipFingerprint=sig;
 const root=by('clips');resetClipThumbObserver();root.replaceChildren();
 if(!clips.length){
   const text=pool.length?'Nenhum clipe corresponde a esses filtros.':'Ainda não há cortes salvos. Marque cenas enquanto assiste ou aguarde a análise.';
   root.append(el('div',text,'empty'));return;
 }
 for(const c of clips)appendClipCard(root,c);
}

function appendClipCard(root,c,partLabel,storyClips=null){

  const card=el('article',null,'clip'),vsrc='/api/clips/'+c.id+'/video',preview=btn('▶','clip-preview',e=>openClipPlayer(c,e.currentTarget,storyClips));preview.setAttribute('aria-label','Reproduzir '+(c.title||'clipe'));preview.dataset.clipId=c.id;card.append(preview);
  const info=el('div',null,'clip-info');if(partLabel)info.append(el('strong',partLabel,'clip-platform'));info.append(el('strong',clipSourceName(c),'clip-streamer'));info.append(el('h3',String(c.series_title||c.suggested_title||c.title||'Corte sem título'),'clip-title'));
  const origin=el('div',null,'clip-origin');origin.append(el('span',clipPlatformName(c),'clip-platform'));origin.append(el('time',clipDate(c),'clip-date'));info.append(origin);
  const metrics=el('div',null,'clip-metrics');metrics.append(el('span',Math.round(Number(c.duration)||0)+' s','clip-duration'));metrics.append(el('span','Pontuação '+Math.round(Number(c.score)||0),'clip-score'));info.append(metrics,studioHelp('Informações do clipe',c.transcript?'Com transcrição':'Sem transcrição','clip:'+c.id));
  const act=el('div',null,'actions clip-actions action-grid');const dl=actionLabel(el('a',null,'btn'),'download','Baixar');dl.href=vsrc;dl.download='CortaLive-'+c.id+'.mp4';dl.onclick=e=>{if(window.CortaLiveAndroid?.downloadClip){e.preventDefault();window.CortaLiveAndroid.downloadClip(c.id)}};act.append(dl);
  act.append(actionButton('share','Compartilhar','btn',()=>{if(window.CortaLiveAndroid?.shareClip)window.CortaLiveAndroid.shareClip(c.id);else if(navigator.share)navigator.share({title:c.title,url:location.origin+vsrc}).catch(()=>{});else notify('Baixe o MP4 para compartilhar.')}));
  act.append(actionButton('edit','Renomear','btn',async()=>{const title=await appInput('Renomear clipe','Digite o novo título.',c.suggested_title||c.title,{maxLength:90});if(title===null)return;try{await api('/api/clips/'+c.id+'/rename','POST',{title:title.trim()});st.clipFingerprint='';notify('Título atualizado.');await refresh()}catch(e){notify(e.message,true)}}));
  act.append(actionButton('trash','Excluir','btn danger',async()=>{await deleteLocalClip(c.id)}));info.append(act);card.append(info);root.append(card);observeClipThumbnail(preview,c.id)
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
 /* Never start the same stream on two motors without confirmation. */ const jobs=data.jobs||[],hasClips=Array.isArray(data.clips),clips=hasClips?data.clips.filter(captureVisible):[];const captures=Number(data.active_captures??jobs.filter(x=>ACTIVE.includes(x.state)&&x.state!=='QUEUED').length);by('countRunning').textContent=Math.min(3,captures)+'/3';by('countClips').textContent=hasClips?clips.length:'—';if(by('clipsCount'))by('clipsCount').textContent=hasClips?clips.length:'—';by('menuClipsCount').textContent=hasClips?Number(data.total_clips??data.clips.length):'—';by('menuLiveCount').textContent=Math.min(3,captures);by('seconds').textContent=fmt(jobs.reduce((a,j)=>a+(j.seconds||0),0));renderJobs(data);renderPreviews(data);renderClips(data);renderChannels(data);renderResourceSettings(data)}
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
   if(by('renderProgress')){by('renderProgress').replaceChildren(el('span','Motor offline — estado da edição indisponível.'));by('renderProgress').classList.remove('hidden')}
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
 ['Armazenamento do motor',Number.isFinite(s.free)?(s.free/1073741824).toFixed(1)+' GB livres':'Indisponível'],
 ['Renderização',d.render?.active?'Em andamento':'Ociosa'],
 ['Edições na fila',String(d.render?.queued??'—')],
 ['Analisador',p.available?label[p.context]||'Não confirmado':'Indisponível'],
 ['Serviço de envio',p.available?(p.paused?'Envios pausados':label[p.sender]||'Não confirmado'):'Indisponível'],
 ['Clipes para revisão com arquivo',String(p.review_available??'—')],
 ['Registros sem arquivo (histórico)',String(p.review_missing??'—')],
 ['Análises híbridas pendentes',String(h.pending_analysis??'—')],
 ['Exclusões pendentes',String(h.pending_delete??'—')],
 ['Falhas híbridas atuais',String(h.failed??'—')],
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
  const all=result.series.flatMap(s=>s.clips),filtered=libraryMatches(all), show=new Set(filtered.map(c=>c.id));
  const fingerprint=JSON.stringify([window.CortaLiveClipFilters?.signature(),...result.series.map(s=>[s.id,s.title,s.closed,s.clips.map(c=>[c.id,c.title,c.series_title,c.score,c.reedited,c.published])])]);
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
  if(!output.children.length)output.append(el('p','Nenhum corte pendente ou falha recente neste motor.','help'));
  if(!message.textContent||message.dataset.error==='yes')message.textContent='As novas tentativas não publicam nada.';
  message.dataset.error='';
 }catch(error){message.dataset.error='yes';message.textContent=error.message;}
 finally{renderItemsBusy=false;reload.disabled=false;}
}
by('clipRenderDetails')?.addEventListener('toggle',()=>{if(by('clipRenderDetails').open)renderDetailsNow();});
by('clipRenderRefresh')?.addEventListener('click',renderDetailsNow);
by('clipQueueOpen')?.addEventListener('click',()=>{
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
async function showStoragePreview(){
 const root=by('clipStorageMetrics'), items=by('clipStorageSessions'), msg=by('clipStorageStatus'), button=by('clipStorageRefresh');
 if(button.disabled)return;
 button.disabled=true;msg.textContent='Calculando espaço e conferindo quais gravações ainda são usadas…';
 try{
  const result=await api('/api/storage-preview'), totals=result.totals||{}, disk=result.disk||{}, cleanup=result.cleanup||{};
  const rows=[['Clipes prontos',sizeForStorage(totals.ready_bytes)],['Versões reeditadas',sizeForStorage(totals.edits_bytes)],
   ['Gravações brutas',sizeForStorage(totals.raw_bytes)],['Processamento remoto',sizeForStorage(totals.remote_bytes)],
   ['Espaço livre',sizeForStorage(disk.free_bytes)],['Prévia de espaço liberável',result.complete===true?sizeForStorage(cleanup.eligible_bytes):'Não confirmado']];
  root.replaceChildren(...rows.map(([key,value])=>{const elmt=el('div',null,'resource-metric');elmt.append(el('span',key),el('strong',value));return elmt;}));
  items.replaceChildren();
  for(const session of result.sessions||[]){
   const row=el('article',null,'management-row');
   const count=Number(session.reedit_count)||0;
   const label=session.protected?'Protegida':session.cleanup_candidate?'Pode entrar na limpeza':'Não confirmada para limpeza';
   row.append(el('strong',session.label||'Gravação'),el('span',sizeForStorage(session.raw_bytes)+' · '+label,'help'));
   if(count)row.append(el('p',count===1?'Esta gravação ainda permite reeditar 1 clipe.':'Esta gravação ainda permite reeditar '+count+' clipes.','help'));
   if(Array.isArray(session.reasons)&&session.reasons.length)row.append(el('p',session.reasons.join(' · '),'help'));
   if(result.raw_session_purge_supported===true && ['DONE','STOPPED'].includes(session.state) && /^[a-f0-9]{32}$/.test(session.job_id||'')){
    const remove=actionButton('trash','Apagar gravação bruta','btn danger',async()=>{
     remove.disabled=true;
     const path='/api/storage-raw/'+session.job_id;
     try{
      const preview=await api(path);
      if(!preview.segments){msg.textContent='Não há trechos brutos para apagar nesta gravação.';return;}
      if(!window.confirm('Apagar '+sizeForStorage(preview.bytes)+' de gravação bruta? Os clipes prontos continuam, mas talvez você não consiga mais reeditar usando o original. Não dá para desfazer.'))return;
      const done=await api(path,'POST',{confirm:true,revision:preview.revision});
      await showStoragePreview();
      msg.textContent=(done.complete?'Bruto apagado.':'A exclusão não terminou.')+' Espaço removido: '+sizeForStorage(done.freed_bytes)+'.';
     }catch(error){msg.textContent=error.message;}
     finally{remove.disabled=false;}
    });
    row.append(remove);
   }
   items.append(row);
  }
  if(!items.children.length)items.append(el('p','Não encontrei gravações brutas neste motor.','help'));
  msg.textContent=(result.warning?result.warning+' ':'')+'É só uma prévia. Nenhum arquivo foi alterado.';
 }catch(error){msg.textContent=error.message;}
 finally{button.disabled=false;}
}
by('clipStorageRefresh')?.addEventListener('click',showStoragePreview);
by('clipStorageOpen')?.addEventListener('click',()=>{
 tab('settings');by('clipStoragePanel').scrollIntoView({block:'start'});showStoragePreview();
});
