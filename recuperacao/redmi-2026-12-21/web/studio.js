(() => {
 const $=s=>document.getElementById(s),base='/api/studio/projects';
 let p=null, pending=Promise.resolve(), waiting=false, watch=0, undo=[], redo=[], suggestion=null;
 const node=(tag,txt,cl)=>{const e=document.createElement(tag);if(txt!=null)e.textContent=txt;if(cl)e.className=cl;return e};
 const btn=(label,f,cl='btn')=>{const b=node('button',label,cl);b.type='button';b.onclick=()=>action(f);return b};
 const status=m=>$('studioStatus').textContent=m;
 const api=async(path,method='GET',body)=>{
   const head={'X-CortaLive-Studio':'1'};
   if(body&&!(body instanceof Blob)){head['Content-Type']='application/json';body=JSON.stringify(body)}
   const r=await fetch(path,{method,headers:head,body,credentials:'same-origin',cache:'no-store'});
   const data=await r.json().catch(()=>null);
   if(!r.ok)throw new Error(data?.error||'Falha na conexão com o Studio');
   return data;
 };
 const action=async f=>{if(waiting)return;waiting=true;try{await f()}catch(e){status(e.message)}finally{waiting=false}};
 const path=(tail='')=>base+'/'+p.id+tail;
 const media=id=>p?.media.find(m=>m.id===id);
 const speed=r=>r.speed??1;
 const length=r=>(r.end-r.start)/speed(r),total=()=>p.timeline.reduce((a,b)=>a+length(b),0);
 const speeds={0.5:'0,5× · Lenta',1:'1× · Normal',1.5:'1,5× · Rápida',2:'2× · Dupla'};
 const pretty=n=>Number(n.toFixed(2))+'s';
 const looks={original:['Original','none'],soft:['Suave','contrast(.88) saturate(.82)'],contrast:['Contraste','contrast(1.14) saturate(1.14)'],mono:['Preto e branco','grayscale(1)'],warm:['Quente','sepia(.55)'],vivid:['Cores vivas','contrast(1.08) saturate(1.5)'],retro:['Retrô suave','contrast(.78) saturate(.55) brightness(1.15)'],cold:['Frio','sepia(.25) saturate(1.15) hue-rotate(175deg)'],dream:['Sonho','blur(1px) brightness(1.11) saturate(1.22)'],cinema:['Cinema','contrast(1.08) saturate(.76) brightness(.95)'],noir:['Noir','grayscale(1) contrast(1.32) brightness(.95)'],pastel:['Pastel','contrast(.85) saturate(.73) brightness(1.13)'],detail:['Detalhes','contrast(1.18) saturate(1.02) brightness(1.05)'],camcorder:['Camcorder','contrast(.90) saturate(.66) brightness(1.07)']};
 const sceneFrames={fit:'Sem cortar',center:'Preencher · centro',left:'Preencher · esquerda',right:'Preencher · direita',top:'Preencher · topo',bottom:'Preencher · base',close:'Close extra'};
 const framePositions={left:'left center',right:'right center',top:'center top',bottom:'center bottom'};
 let sceneTuningOpen=false;
 // Free frame model: start
 function frameGeometry(c,canvasRatio,sourceRatio){
   const w=c.zoom*Math.max(1,sourceRatio/canvasRatio),h=c.zoom*Math.max(1,canvasRatio/sourceRatio);
   return {w,h,left:(1-w)*c.x,top:(1-h)*c.y};
 }
 function framePan(c,canvasRatio,sourceRatio,dx,dy){
   const g=frameGeometry(c,canvasRatio,sourceRatio);
   return {...c,x:Math.abs(1-g.w)<.0001?c.x:round(cap(c.x+dx/(1-g.w),0,1)),
     y:Math.abs(1-g.h)<.0001?c.y:round(cap(c.y+dy/(1-g.h),0,1))};
 }
 function frameZoom(c,canvasRatio,sourceRatio,value,anchorX=.5,anchorY=.5){
   const old=frameGeometry(c,canvasRatio,sourceRatio),zoom=round(cap(value,.25,3));
   const next=frameGeometry({...c,zoom},canvasRatio,sourceRatio);
   const left=anchorX-(anchorX-old.left)/old.w*next.w,top=anchorY-(anchorY-old.top)/old.h*next.h;
   return {zoom,x:Math.abs(1-next.w)<.0001?c.x:round(cap(left/(1-next.w),0,1)),
     y:Math.abs(1-next.h)<.0001?c.y:round(cap(top/(1-next.h),0,1))};
 }
 // Free frame model: end
 function sourceRatio(row,el){
   const m=media(row.media),w=m?.width||el?.videoWidth||el?.naturalWidth,h=m?.height||el?.videoHeight||el?.naturalHeight;
   return w>0&&h>0?w/h:outputFormats[p?.format||'9:16'][1];
 }
 function paintSceneFrame(scene){
   const base=editedAssets.get('base')?.el;if(!base)return;
   const mode=Object.hasOwn(sceneFrames,scene.row.frame)?scene.row.frame:'fit';
   const crop=scene.row.frameCrop,sr=sourceRatio(scene.row,base),cr=outputFormats[p?.format||'9:16'][1];
   const key=crop?'manual:'+crop.x+':'+crop.y+':'+crop.zoom+':'+sr+':'+cr:mode;
   if(base.dataset.frameMode===key)return;
   base.dataset.frameMode=key;
   const g=crop?frameGeometry(crop,cr,sr):null;
   base.style.objectFit=crop?'fill':mode!=='fit'?'cover':'contain';
   base.style.objectPosition=crop?'center':framePositions[mode]||'center';
   base.style.width=g?(g.w*100)+'%':'';
   base.style.height=g?(g.h*100)+'%':'';
   base.style.left=g?(g.left*100)+'%':'';
   base.style.top=g?(g.top*100)+'%':'';
   base.style.right=g?'auto':'';base.style.bottom=g?'auto':'';
   base.style.transform=!crop&&mode==='close'?'scale(1.16)':'';
 }
 const transitions={cut:'Corte seco',black:'Escurecer',white:'Clarear',blue:'Passagem azul',rose:'Passagem rosa',amber:'Passagem dourada',cinematic:'Cinema · suave',flash_soft:'Luz suave · rápida',mint:'Passagem verde'};
 const dipColors={black:'#000000',white:'#ffffff',blue:'#173661',rose:'#b42352',amber:'#ff9429',cinematic:'#000000',flash_soft:'#ffffff',mint:'#247c6d'};
 const transitionHalf={cinematic:.50,flash_soft:.12,mint:.32};
 function state(){return structuredClone({timeline:p.timeline,layers:p.layers,music:p.music,voice:p.voice,format:p.format||"9:16",resolution:p.resolution||720})}
 function edit(fn){
   stopPlayback();
   const before=state(), next=state(), cur=p.id;
   fn(next);
   const newLength=next.timeline.reduce((t,r)=>t+length(r),0);
   const fit=r=>{
     const available=Math.floor((newLength-r.at+.0000001)*1000)/1000;
     if(available<.2)return null;
     return {...r,end:Math.min(r.end,round(r.start+available))};
   };
   if(Number.isFinite(newLength)&&newLength<total()-.001){
     next.layers=next.layers.map(fit).filter(Boolean);
     if(next.music)next.music=fit(next.music);
   }
   pending=pending.catch(()=>{}).then(async()=>{
     try{
       const saved=await api(path('/save'),'POST',{revision:p.revision,...next});
       if(p.id===cur){undo.push(before);if(undo.length>40)undo.shift();redo=[];p=saved;suggestion=null;draw();status('Rascunho salvo')}
     }catch(e){draw();throw e}
   });
   return pending;
 }
 const actionField=(label,v,step=.1)=>{
   const lab=node('label',label), input=node('input');
   input.type='number';input.value=v;input.step=step;input.min=0;lab.append(input);
   return [lab,input];
 };
 function see(m,at=0){
   clearMonitor();screen.dataset.mode='source';
   const src=path('/media/'+m.id);
   const item=node(m.kind==='image'?'img':m.kind==='audio'?'audio':'video');
   if(m.kind!=='image'){item.controls=true;item.playsInline=true;item.preload='metadata';item.onloadedmetadata=()=>{if(at)item.currentTime=at}}
   else item.alt=m.label;
   item.src=src;screen.replaceChildren(item);
 }
 // The editor and the renderer share the saved source offsets. The browser
 // monitor is only an interactive approximation; the rendered preview stays available.
 const round=n=>Math.round(n*1000)/1000, cap=(n,a,b)=>Math.max(a,Math.min(b,n));
 // Studio framing model: start
 const outputFormats={'9:16':['Vertical',9/16],'16:9':['Paisagem',16/9],'1:1':['Quadrado',1]};
 function normalBox({x=0,y=0,size=1}){
   size=round(cap(size,.1,1));
   return {x:round(cap(x,0,1-size)),y:round(cap(y,0,1-size)),size};
 }
 const moveBox=(b,dx,dy)=>normalBox({...b,x:b.x+dx,y:b.y+dy});
 const resizeBox=(b,delta)=>normalBox({...b,size:cap(b.size+delta,.1,1-Math.max(b.x,b.y))});
 // Studio framing model: end
 let overlayGesture=null,frameDraft=null;
 const framePointers=new Map();
 let cursor=0, selected={key:'timeline',i:0},playing=false,frame=0,clock=0,zoom=1;
 const statusLine=$('studioStatus'),statusAnchor=document.createComment('studio-status');statusLine.before(statusAnchor);
 const work=$('studioWork'), screen=$('studioScreen'), originalButtons=$('studioPreview').parentElement;
 const oldEdit=$('studioTimeline').parentElement, timelineList=$('studioTimeline'), layerList=$('studioLayers'), mix=$('studioMix');
 const back=$('studioBack'),title=$('studioProjectName'), undoButton=$('studioUndo'), duration=$('studioLength');
 const header=node('div',null,'studio-top'), name=node('div',null,'studio-name');
 name.append(node('span','CORTALIVE / ESTÚDIO'),title);
 header.append(back,name,$('studioExport'));
 const monitor=node('div',null,'studio-monitor'), stage=node('div',null,'studio-stage');
 const exportSettings=node('div',null,'studio-output-settings');
 function choice(label,opts,change){
   const wrap=node('label',label),select=node('select');
   for(const [value,title] of opts){const o=node('option',title);o.value=value;select.append(o)}
   select.onchange=()=>action(()=>change(select.value));
   wrap.append(select);exportSettings.append(wrap);return select;
 }
 const formatPick=choice('Formato do vídeo',Object.entries(outputFormats).map(([id,[title]])=>[id,title+' '+id]),v=>edit(d=>d.format=v));
 const qualityPick=choice('Qualidade do MP4',[[720,'720p'],[1080,'1080p']],v=>edit(d=>d.resolution=Number(v)));
 const exportAdvanced=node('details',null,'studio-export-advanced');
 exportAdvanced.append(node('summary','Qualidade de exportação'),qualityPick.parentElement);
 const monitorBar=node('div',null,'studio-transport');
 const play=btn('Reproduzir',()=>playing?stopPlayback():resumePlayback(),'studio-play');
 const time=node('output','00:00.0 / 00:00.0');
 const seek=node('input');seek.type='range';seek.min=0;seek.max=0;seek.step=.01;seek.setAttribute('aria-label','Posição no projeto');
 seek.oninput=()=>{stopPlayback();showAt(Number(seek.value),true)};
 const exportPanel=node('div',null,'studio-export-result');
 exportPanel.hidden=true;exportPanel.setAttribute('aria-label','MP4 exportado');
 exportPanel.append($('studioShareExport'),$('studioDownload'));
 monitorBar.append(play,time,seek);stage.append(screen);monitor.append(stage,exportPanel,monitorBar,exportSettings,originalButtons,exportAdvanced);
 const bar=node('div',null,'studio-tools studio-workflow');bar.setAttribute('aria-label','Ações de edição');
 const split=btn('Dividir no cursor',splitAt,'btn primary studio-cut-now');
 const frameShortcut=btn('Enquadrar cena',frameSceneAtCursor,'btn studio-frame-jump');
 const workshopHelp=node('p',null,'studio-cut-help');workshopHelp.id='studio-cut-help';
 split.setAttribute('aria-describedby','studio-cut-help');
 const trimPanel=node('details',null,'studio-quick-trim');
 const trimSummary=node('summary','Cortar vídeo');
 const trimGuide=node('p','Arraste as duas alças verdes. Toque na faixa para ver qualquer ponto.','studio-quick-trim-guide');
 const trimStatus=node('p',null,'studio-quick-trim-status');trimStatus.setAttribute('role','status');
 const trimBar=node('div',null,'studio-quick-trim-range');
 const trimFill=node('span',null,'studio-quick-trim-fill'),trimCursor=node('span',null,'studio-quick-trim-cursor');
 const trimLeft=node('button','❯','studio-trim-handle studio-trim-start'),trimRight=node('button','❮','studio-trim-handle studio-trim-end');
 for(const [h,label,edge] of [[trimLeft,'Início do corte','from'],[trimRight,'Fim do corte','to']]){
   h.type='button';h.dataset.edge=edge;h.setAttribute('role','slider');h.setAttribute('aria-label',label);h.setAttribute('aria-orientation','horizontal');
   h.onkeydown=e=>{
     const n={ArrowLeft:-.1,ArrowDown:-.1,ArrowRight:.1,ArrowUp:.1,PageDown:-1,PageUp:1}[e.key];
     if(n===undefined)return;e.preventDefault();
     if(trimMarks)setTrimEdge(edge,trimMarks[edge]+n);
   };
   h.onclick=()=>{if(trimMarks){trimEdge=edge;updateTrim()}};
 }
 trimBar.append(trimFill,trimCursor,trimLeft,trimRight);
 const trimTimes=node('div',null,'studio-trim-times');
 const trimFrom=btn('Início 00:00.0',()=>focusTrimEdge('from')),trimTo=btn('Fim 00:00.0',()=>focusTrimEdge('to'));
 trimTimes.append(trimFrom,trimTo);
 const trimTools=node('div',null,'studio-quick-trim-actions');
 const trimKeep=btn('Aplicar corte',keepTrim,'btn primary'),trimClear=btn('Restaurar seleção',()=>{const scene=trimScene();if(scene){trimMarks={id:p.id,rev:p.revision,scene:scene.i,from:scene.at,to:scene.end};trimSeek(scene,scene.at);updateTrim()}});
 const trimPreview=btn('▶ Ver trecho',previewTrim);
 const trimTrackHint=node('p','As outras cenas ficam na montagem; música e camadas excedentes são aparadas.','studio-quick-trim-guide');
 let trimMarks=null,trimEdge='from',trimGesture=null;
 const nudge=delta=>{if(trimMarks)setTrimEdge(trimEdge,trimMarks[trimEdge]+delta)};
 const trimNudges=node('div',null,'studio-trim-nudges');
 for(const [label,delta] of [['−1 s',-1],['−0,1 s',-.1],['+0,1 s',.1],['+1 s',1]])trimNudges.append(btn(label,()=>nudge(delta)));
 trimTools.append(trimPreview,trimKeep,trimClear);
 trimPanel.append(trimSummary,trimGuide,trimBar,trimTimes,trimNudges,trimStatus,trimTools,trimTrackHint);
 trimPanel.addEventListener('toggle',()=>{if(trimPanel.open){if(frameDraft)closeFreeFrame(true);initTrim();updateTrim()}});
 trimBar.addEventListener('pointerdown',e=>{
   if(waiting||!e.isPrimary||e.button!==0||!initTrim())return;
   e.preventDefault();
   stopPlayback();
   const edge=e.target.closest('.studio-trim-handle')?.dataset.edge||'cursor';
   const scene=trimScene(),r=trimBar.getBoundingClientRect();
   const offset=edge==='cursor'?0:e.clientX-(r.left+r.width*(trimMarks[edge]-scene.at)/length(scene.row));
   trimGesture={id:e.pointerId,edge,before:{...trimMarks},offset};
   trimBar.setPointerCapture(e.pointerId);dragTrim(e);
 });
 trimBar.addEventListener('pointermove',e=>{if(trimGesture?.id===e.pointerId)dragTrim(e)});
 trimBar.addEventListener('pointerup',e=>{if(trimGesture?.id===e.pointerId){dragTrim(e);trimGesture=null}});
 trimBar.addEventListener('pointercancel',e=>{if(trimGesture?.id===e.pointerId){trimMarks=trimGesture.before;trimGesture=null;updateTrim()}});
 const minus=btn('−',()=>changeZoom(.5)),plus=btn('+',()=>changeZoom(2));
 minus.setAttribute('aria-label','Reduzir zoom');plus.setAttribute('aria-label','Aumentar zoom');
 const zoomBox=node('div',null,'studio-zoom');zoomBox.append(minus,plus);
 const openMedia=btn('+ Mídia',()=>showTool(panel));
 const openTrim=btn('Cortar',()=>{stopPlayback();trimMarks=null;initTrim();showTool(trimPanel);updateTrim()},'btn primary studio-cut-now');
 const openSound=btn('Som',()=>showTool(sound));
 const redoButton=btn('Refazer',()=>historyStep(redo,undo,'Mudança refeita'));
 bar.append(openMedia,openTrim,frameShortcut,openSound);
 const editActions=node('div',null,'studio-edit-actions');
 split.className='btn';
 const openFX=btn('Efeitos',()=>{
   const scene=located(cursor);
   if(!scene){status('Adicione uma foto ou um vídeo para usar efeitos.');return}
   showTool(null);stopPlayback();selected={key:'timeline',i:scene.i};
   sceneTuningOpen=true;reflectSelection();inspect();showAt(cursor,true);
   info.querySelector('.studio-advanced')?.scrollIntoView?.({block:'nearest'});
 });
 editActions.append(split,undoButton,openFX);
 const secondaryTools=node('details',null,'studio-more-tools');
 secondaryTools.append(node('summary','Mais ferramentas da linha do tempo'),redoButton,zoomBox);
 const board=node('div',null,'studio-board'), scroller=node('div',null,'studio-scroll'), grid=node('div',null,'studio-grid');
 const ruler=node('div',null,'studio-ruler'), indicator=node('div',null,'studio-cursor');
 const audioList=node('div');audioList.id='studioAudioTrack';
 const keys=node('div',null,'studio-labels');for(const label of ['Tempo','Cenas','Camadas','Música'])keys.append(node('div',label));
 grid.append(ruler,timelineList,layerList,audioList,indicator);scroller.append(grid);board.append(keys,scroller);
 for(const lane of [timelineList,layerList,audioList])lane.classList.add('studio-lane');
 const inspector=node('div',null,'studio-inspector'), info=node('div',null,'studio-inspector-slot');
 inspector.append(info);
 const panel=node('details',null,'studio-section'),panels=node('div',null,'studio-extras');
 const rawFile=$('studioFile'),fileRow=rawFile.parentElement;
 const gallery=node('input');gallery.type='file';gallery.accept='image/*,video/*';gallery.multiple=true;gallery.hidden=true;
 gallery.setAttribute('aria-label','Fotos e vídeos da galeria');
 const importActions=node('div',null,'studio-import-actions');
 importActions.append(btn('Abrir galeria',()=>gallery.click(),'btn primary studio-gallery-pick'),
   btn('Outros arquivos',()=>rawFile.click(),'btn'));
 const importHelp=node('p','Escolha fotos e vídeos do celular. Para áudio, use Outros arquivos.','studio-import-help');
 fileRow.hidden=true;
 panel.append(node('summary','Mídias e importação'),importActions,importHelp,gallery,fileRow,$('studioMedia'));
 const sound=node('details',null,'studio-section');sound.append(node('summary','Som e trilhas'),mix,$('studioCatalog'));
 const assist=node('details',null,'studio-section');assist.append(node('summary','Sugestões de cenas e imagens'),$('studioSuggest'),$('studioHints'));
 panels.append(panel,sound,assist);
 function showTool(target){
   if(frameDraft)closeFreeFrame(true);
   for(const section of [panel,trimPanel,sound,assist])section.open=section===target;
   target?.scrollIntoView?.({block:'nearest'});
 }
 const editSpace=node('div',null,'studio-editor'), workspace=node('div',null,'studio-workspace');
 const framePanel=node('section',null,'studio-free-frame-panel');framePanel.hidden=true;
 const frameHeading=node('strong','Enquadramento livre');
 const frameHelp=node('p','Arraste a imagem com um dedo. Use dois dedos para ampliar ou reduzir.','studio-free-frame-help');
 const frameValue=node('output','100%'),frameSlider=node('input');frameSlider.type='range';frameSlider.min=25;frameSlider.max=300;frameSlider.step=1;
 frameSlider.setAttribute('aria-label','Zoom do enquadramento');
 frameSlider.oninput=()=>{if(frameDraft)zoomFreeFrame(Number(frameSlider.value)/100)};
 const frameZoomRow=node('div',null,'studio-free-frame-zoom');
 frameZoomRow.append(btn('−',()=>zoomFreeFrame(frameDraft.crop.zoom-.1)),frameSlider,frameValue,btn('+',()=>zoomFreeFrame(frameDraft.crop.zoom+.1)));
 const frameBtns=node('div',null,'studio-free-frame-actions');
 frameBtns.append(btn('Encaixar',()=>resetFreeFrame('fit')),btn('Centralizar',()=>resetFreeFrame('center')),
   btn('Cancelar',()=>closeFreeFrame(true)),btn('Aplicar enquadramento',saveFreeFrame,'btn primary'));
 framePanel.append(frameHeading,frameHelp,frameZoomRow,frameBtns);
 const frameSurface=node('div',null,'studio-free-frame-surface');
 frameSurface.setAttribute('aria-label','Área de arrastar e ampliar a imagem');
 frameSurface.addEventListener('pointerdown',e=>{
   if(!frameDraft||waiting||e.button!==0)return;e.preventDefault();stopPlayback();
   if(framePointers.size>=2)return;framePointers.set(e.pointerId,{x:e.clientX,y:e.clientY});frameSurface.setPointerCapture(e.pointerId);
 });
 frameSurface.addEventListener('pointermove',e=>{
   if(!frameDraft||!framePointers.has(e.pointerId))return;e.preventDefault();
   const old=[...framePointers.values()],r=screen.getBoundingClientRect();
   framePointers.set(e.pointerId,{x:e.clientX,y:e.clientY});const now=[...framePointers.values()];
   if(!r.width||!r.height)return;
   const scene=freeFrameScene();if(!scene)return;
   const sr=sourceRatio(scene.row,editedAssets.get('base')?.el),cr=outputFormats[p.format||'9:16'][1];
   let c=frameDraft.crop;
   if(now.length===2){
     const dist=a=>Math.hypot(a[0].x-a[1].x,a[0].y-a[1].y);
     const mid=a=>({x:(a[0].x+a[1].x)/2,y:(a[0].y+a[1].y)/2});
     const a=mid(old),b=mid(now);
     if(dist(old)>2)c=frameZoom(c,cr,sr,c.zoom*dist(now)/dist(old),(a.x-r.left)/r.width,(a.y-r.top)/r.height);
     c=framePan(c,cr,sr,(b.x-a.x)/r.width,(b.y-a.y)/r.height);
   }else c=framePan(c,cr,sr,(now[0].x-old[0].x)/r.width,(now[0].y-old[0].y)/r.height);
   frameDraft.crop=c;drawFreeFrame(scene);
 });
 for(const type of ['pointerup','pointercancel','lostpointercapture'])frameSurface.addEventListener(type,e=>framePointers.delete(e.pointerId));
 frameSurface.addEventListener('wheel',e=>{if(!frameDraft)return;e.preventDefault();const r=screen.getBoundingClientRect();
   zoomFreeFrame(frameDraft.crop.zoom*Math.exp(-e.deltaY*.002),(e.clientX-r.left)/r.width,(e.clientY-r.top)/r.height);
 },{passive:false});
 monitor.insertBefore(trimPanel,exportSettings);monitor.insertBefore(framePanel,exportSettings);
 editSpace.append(bar,duration,board,editActions,workshopHelp,inspector,secondaryTools,panels);workspace.append(monitor,editSpace);
 work.replaceChildren(header,workspace);
 const stateRow=node('div',null,'studio-state-row'), meter=node('progress');meter.max=100;meter.hidden=true;meter.setAttribute('aria-label','Progresso da exportação ou prévia');stateRow.append(meter);header.after(stateRow);oldEdit.remove();
 // Beat marks: pure editor model start
 const cleanBeats=value=>Array.isArray(value)?[...new Set(value.filter(t=>Number.isFinite(t)&&t>=0&&t<=600).map(round))].sort((a,b)=>a-b).slice(0,120):[];
 const markBeat=(marks,t)=>marks.some(v=>Math.abs(v-t)<.04)||marks.length>=120?marks:cleanBeats([...marks,t]);
 const neighborBeat=(marks,t,d)=>d>0?marks.find(v=>v>t+.02):marks.findLast(v=>v<t-.02);
 // Beat marks: pure editor model end
 let beats=[];
 const beatKey=()=>p&&'cortalive:studio:beats:'+p.id;
 function restoreBeats(){
   try{beats=cleanBeats(JSON.parse(localStorage.getItem(beatKey())||'[]'))}catch{beats=[]}
 }
 const visibleBeats=()=>beats.filter(t=>t<=total()+.001);
 function saveBeats(){
   try{localStorage.setItem(beatKey(),JSON.stringify(beats))}catch{}
   drawTracks();
 }
 const beatBar=node('div',null,'studio-beat-controls');
 const beatCount=node('output',null,'studio-beat-count');
 beatBar.setAttribute('aria-label','Marcas de batida');
 const beatAdd=btn('Marcar batida',()=>{
   if(!total())return;
   const next=markBeat(beats,cursor);
   if(next===beats){status(beats.length>=120?'Limite de 120 marcas no projeto.':'Já tem uma marca aqui.');return}
   beats=next;saveBeats();status('Batida marcada em '+timecode(cursor));
 });
 function jumpBeat(dir){
   const t=neighborBeat(visibleBeats(),cursor,dir);
   if(t===undefined){status('Não há outra marca nessa direção.');return}
   stopPlayback();showAt(t,true);
 }
 const beatBack=btn('Batida anterior',()=>jumpBeat(-1)),beatNext=btn('Próxima batida',()=>jumpBeat(1));
 const beatRemove=btn('Remover marca no cursor',()=>{
   const i=beats.findIndex(t=>Math.abs(t-cursor)<.045);
   if(i<0){status('Toque em uma marca da régua antes de remover.');return}
   beats.splice(i,1);saveBeats();status('Marca removida');
 });
 beatBar.append(beatAdd,beatBack,beatNext,beatRemove,beatCount);
 secondaryTools.append(beatBar);
 const editedAssets=new Map();
 if(window.ResizeObserver) new ResizeObserver(()=>{if(p&&scroller.clientWidth)drawTracks()}).observe(scroller);
 function stopPlayback(){playing=false;cancelAnimationFrame(frame);play.textContent='Reproduzir';trimPreview.textContent='▶ Ver trecho';screen.classList.remove('studio-playing');screen.querySelectorAll('video,audio').forEach(x=>x.pause())}
 function clearMonitor(){stopPlayback();if(frameDraft)closeFreeFrame(false);overlayGesture=null;editedAssets.clear();screen.replaceChildren()}
 function timecode(t){
   const v=Math.floor(t*10+.0001), min=Math.floor(v/600),secs=Math.floor(v/10)%60;
   return String(min).padStart(2,'0')+':'+String(secs).padStart(2,'0')+'.'+(v%10);
 }
 function located(t){
   let at=0;
   for(let i=0;i<p.timeline.length;i++){
     const row=p.timeline[i], end=at+length(row);
     if(t<end || i===p.timeline.length-1)return {row,i,at,end};
     at=end;
   }
   return null;
 }
 function positionAt(key,i){
   if(key==='timeline')return p.timeline.slice(0,i).reduce((s,r)=>s+length(r),0);
   return key==='music'?(p.music?.at??0):(p.layers[i]?.at??0);
 }
 function slot(key,m,t,force,{silent=false,volume=1,rate=1}={}){
   const old=editedAssets.get(key);
   if(!m){if(old){old.el.remove();editedAssets.delete(key)}return}
   let el=old?.el;
   if(!old||old.id!==m.id||el.parentElement!==screen){
     old?.el.remove();
     el=node(m.kind==='image'?'img':m.kind==='audio'?'audio':'video',null,'studio-live-'+key);
     if(m.kind==='image')el.alt='';else{el.playsInline=true;el.preload='auto'}
     el.src=path('/media/'+m.id);
     screen.append(el);editedAssets.set(key,{id:m.id,el});
     force=true;
   }
   if(m.kind==='image')return el;
   el.muted=silent;el.volume=cap(volume,0,1);
   if(el.playbackRate!==rate)el.playbackRate=rate;
   if('preservesPitch' in el)el.preservesPitch=true;
   el.onerror=()=>{if(playing&&screen.contains(el)){stopPlayback();status('Não foi possível reproduzir esta mídia. Tente a prévia renderizada.')}};
   if(force||Math.abs(el.currentTime-t)>.35){
     if(el.readyState)el.currentTime=t;
     else el.onloadedmetadata=()=>{if(el.parentElement===screen)el.currentTime=t};
   }
   if(playing&&el.paused&&!el.dataset.starting){
     el.dataset.starting='1';
     el.play().catch(e=>{if(playing&&screen.contains(el)&&e.name!=='AbortError'){
       stopPlayback();status('A reprodução da mídia falhou. Tente a prévia renderizada.');
     }}).finally(()=>delete el.dataset.starting);
   }else if(!playing&&!el.paused)el.pause();
   return el;
 }
 function paintSceneFx(scene,near){
   const base=editedAssets.get('base')?.el, model=looks[scene.row.effect]||looks.original;
   if(base&&base.style.filter!==model[1])base.style.filter=model[1];
   const local=near-scene.at, span=length(scene.row);
   const old=p.timeline[scene.i-1], next=p.timeline[scene.i+1];
   const dip=(row,kind,distance)=>{
     if(!row||!Object.hasOwn(dipColors,kind))return null;
     const half=Math.min(transitionHalf[kind]??.25,span/4,length(row)/4);
     return distance<half&&half>0?{kind,amount:cap(1-distance/half,0,1)}:null;
   };
   const incoming=dip(old,scene.row.transition,local);
   const outgoing=dip(next,next?.transition,span-local);
   const active=incoming||outgoing;
   let dim=screen.querySelector('.studio-live-fade');
   if(!active){if(dim)dim.remove();return}
   if(!dim){dim=node('div',null,'studio-live-fade');dim.setAttribute('aria-hidden','true');screen.append(dim)}
   dim.style.backgroundColor=dipColors[active.kind];
   dim.style.opacity=active.amount;
 }
 function paintBox(el,b){
   el.style.left=(b.x*100)+'%';el.style.top=(b.y*100)+'%';
   el.style.width=el.style.height=(b.size*100)+'%';
 }
 function positionLayer(el,row,box=normalBox(row)){
   el.classList.add('studio-positioned-layer');paintBox(el,box);
   el.style.background=Object.hasOwn(row,'size')?'transparent':'#000';
   if(overlayGesture&&overlayGesture.key===el.dataset.layerKey)el.style.background='transparent';
 }
 function layerEditor(key,index,row,el){
   let frame=screen.querySelector('.studio-layer-selection');
   if(!frame){
     frame=node('div',null,'studio-layer-selection');frame.setAttribute('aria-hidden','true');
     frame.append(node('span',null,'studio-layer-resize'));screen.append(frame);
     frame.onpointerdown=e=>{
       if(waiting||playing||!e.isPrimary||e.button!==0)return;
       e.preventDefault();
       const r=screen.getBoundingClientRect(), box=normalBox(row);
       if(!r.width||!r.height)return;
       overlayGesture={id:e.pointerId, key, index, revision:p.revision, x:e.clientX, y:e.clientY, w:r.width,h:r.height, origin:box,box, resize:e.target.classList.contains('studio-layer-resize')};
       frame.setPointerCapture(e.pointerId);
     };
     frame.onpointermove=e=>{
       const g=overlayGesture;if(!g||g.id!==e.pointerId)return;
       const dx=(e.clientX-g.x)/g.w,dy=(e.clientY-g.y)/g.h;
       g.box=g.resize?resizeBox(g.origin,Math.abs(dx)>=Math.abs(dy)?dx:dy):moveBox(g.origin,dx,dy);
       paintBox(frame,g.box);positionLayer(el,{...row,size:g.box.size},g.box);
     };
     const finish=(e,commit)=>{
       const g=overlayGesture;if(!g||g.id!==e.pointerId)return;
       overlayGesture=null;
       const changed=['x','y','size'].some(k=>g.box[k]!==g.origin[k]);
       if(commit&&changed&&p?.revision===g.revision&&!waiting){
         action(()=>edit(draft=>Object.assign(draft.layers[g.index],g.box)));
       }else showAt(cursor);
     };
     frame.onpointerup=e=>finish(e,true);
     frame.onpointercancel=e=>finish(e,false);
     frame.dataset.layerKey=key;
   }
   paintBox(frame,overlayGesture?.box||normalBox(row));
 }
 function songVolume(song,at){
   if(!song)return 0;
   const d=length(song), local=at-song.at;
   if(local<0||local>=d)return 0;
   const fadeIn=song.fade_in?cap(local/song.fade_in,0,1):1;
   const fadeOut=song.fade_out?cap((d-local)/song.fade_out,0,1):1;
   return song.volume*Math.min(fadeIn,fadeOut);
 }
 function paintSceneTitle(scene,near){
   const data=scene.row.title, local=near-scene.at;
   let tag=screen.querySelector('.studio-live-title');
   if(!data?.text||local<0||local>=Math.min(data.duration,length(scene.row))){
     tag?.remove();return;
   }
   if(!tag){tag=node('div',null,'studio-live-title');tag.setAttribute('aria-hidden','true');screen.append(tag)}
   if(tag.textContent!==data.text){
     tag.textContent=data.text;
     tag.style.setProperty('--studio-title-fit',(84/Array.from(data.text).length)+'cqw');
   }
   tag.dataset.titleColor=data.color==='white'?'white':'gold';
 }
 function showAt(value,force=false){
   if(!p)return;
   cursor=cap(value,0,total());seek.value=cursor;time.textContent=timecode(cursor)+' / '+timecode(total());
   updateCutAvailability();
   indicator.style.left=(cursor/Math.max(total(),.01)*100)+'%';
   const scene=located(cursor);
   if(!screen.matches('[data-mode="timeline"]')){clearMonitor();screen.dataset.mode='timeline'}
   if(!scene){screen.textContent='Importe uma mídia e adicione a primeira cena.';return}
   if(!screen.children.length)screen.replaceChildren();
   const near=Math.max(0,Math.min(cursor,total()-.001));
   const previousBase=editedAssets.get('base')?.el;
   const baseAsset=slot('base',media(scene.row.media),scene.row.start+cap(near-scene.at,0,length(scene.row))*speed(scene.row),
     force||previousBase?.dataset.sceneIndex!==String(scene.i),{volume:p.voice,rate:speed(scene.row)});
   if(baseAsset)baseAsset.dataset.sceneIndex=String(scene.i);
   if(frameDraft&&!freeFrameScene())closeFreeFrame(false);
   if(frameDraft){paintSceneFrame({...scene,row:{...scene.row,frameCrop:frameDraft.crop}});if(frameSurface.parentElement!==screen)screen.append(frameSurface);}
   else paintSceneFrame(scene);
   paintSceneFx(scene,near);
   paintSceneTitle(scene,near);
   const activeKeys=new Set();
   let outlined=false;
   p.layers.forEach((row,index)=>{
     if(row.at>near||near>=row.at+length(row))return;
     const key='overlay-'+index;
     const el=slot(key,media(row.media),row.start+near-row.at,force,{silent:true});
     if(!el)return;
     el.dataset.layerKey=key;el.style.zIndex=String(2+index);activeKeys.add(key);
     positionLayer(el,row,overlayGesture?.key===key?overlayGesture.box:undefined);
     if(!playing&&selected.key==='layers'&&selected.i===index){
       const frame=screen.querySelector('.studio-layer-selection');
       if(frame&&(frame.dataset.layerKey!==key||force)&&!overlayGesture)frame.remove();
       layerEditor(key,index,row,el);outlined=true;
     }
   });
   for(const key of editedAssets.keys())if(key.startsWith('overlay-')&&!activeKeys.has(key))slot(key,null,0,false);
   if(!outlined&&!overlayGesture)screen.querySelector('.studio-layer-selection')?.remove();
   const song=p.music, audible=song&&near>=song.at&&near<song.at+length(song);
   slot('music',audible&&media(song.media),song?.start+near-song?.at,force,{volume:songVolume(song,near)});
 }
 function resumePlayback(until=null){
   if(!(total()>0))return;
   const limit=until==null?total():cap(until,0,total());
   if(cursor>=total()-.001)cursor=0;
   showAt(cursor,true);playing=true;screen.classList.add('studio-playing');play.textContent='Pausar';clock=performance.now()-cursor*1000;
   showAt(cursor);
   function tick(now){
     if(!playing)return;
     const videos=screen.querySelectorAll('video');
     if([...videos].some(v=>v.error)){stopPlayback();status('A prévia não conseguiu abrir esta mídia. Tente a prévia renderizada.');return}
     if([...videos].some(v=>v.readyState<2))clock=now-cursor*1000;
     else {
       const t=(now-clock)/1000;
       if(t>=limit){showAt(until==null?limit:Math.max(0,limit-.001),true);stopPlayback();return;}
       showAt(t);
     }
     frame=requestAnimationFrame(tick);
   }
   frame=requestAnimationFrame(tick);
 }
 function changeZoom(delta){zoom=cap(zoom*delta,1,8);drawTracks()}
 function cutPoint(){
   const scene=located(cursor);
   if(!scene)return null;
   const start=Math.round(scene.row.start*1000),end=Math.round(scene.row.end*1000);
   const t=round(scene.row.start+(cursor-scene.at)*speed(scene.row)), at=Math.round(t*1000);
   return at-start>=200&&end-at>=200?{scene,t}:null;
 }
 function updateCutAvailability(){
   const hasScene=Boolean(p?.timeline.length),ready=hasScene&&Boolean(cutPoint());
   split.disabled=!ready;frameShortcut.disabled=!hasScene;
   const hint=!hasScene?'Comece em + Mídia e toque em Adicionar cena.':
     ready?'Divida no ponto mostrado na prévia. Depois, toque no trecho para ajustar ou remover.':
     'Arraste o controle da prévia ou toque na linha do tempo, longe da borda da cena.';
   if(workshopHelp.textContent!==hint)workshopHelp.textContent=hint;
   updateTrim();
 }
 function trimScene(){
   if(!p?.timeline.length)return null;
   if(trimMarks&&(trimMarks.id!==p.id||trimMarks.rev!==p.revision))trimMarks=null;
   if(!trimMarks)return located(cursor);
   const i=trimMarks.scene,row=p.timeline[i];
   if(!row){trimMarks=null;return located(cursor);}
   const at=positionAt('timeline',i);
   return {row,i,at,end:at+length(row)};
 }
 // Trim gesture model: start
 function trimBound(scene,from,to,edge,value){
   const minimum=Math.max(.2,.2/speed(scene.row));
   if(!Number.isFinite(value))return edge==='from'?from:to;
   return round(edge==='from'?cap(value,scene.at,Math.max(scene.at,to-minimum)):
      cap(value,Math.min(scene.end,from+minimum),scene.end));
 }
 // Trim gesture model: end
 function trimReady(scene,from,to){
   if(!scene||!Number.isFinite(from)||!Number.isFinite(to)||from<scene.at-.001||to>scene.end+.001)return false;
   const x=Math.round((scene.row.start+(from-scene.at)*speed(scene.row))*1000);
   const y=Math.round((scene.row.start+(to-scene.at)*speed(scene.row))*1000);
   return to-from>=.199999&&y-x>=200;
 }
 function initTrim(){
   const scene=trimScene();if(!scene)return null;
   if(!trimMarks)trimMarks={id:p.id,rev:p.revision,scene:scene.i,from:scene.at,to:scene.end};
   return scene;
 }
 function trimSeek(scene,t){
   stopPlayback();showAt(cap(t,scene.at,Math.max(scene.at,scene.end-.001)),true);
 }
 function focusTrimEdge(edge){
   const scene=initTrim();if(!scene)return;
   trimEdge=edge;trimSeek(scene,trimMarks[edge]);updateTrim();
 }
 function setTrimEdge(edge,value){
   const scene=initTrim();if(!scene)return;
   trimEdge=edge;trimMarks[edge]=trimBound(scene,trimMarks.from,trimMarks.to,edge,value);
   trimSeek(scene,trimMarks[edge]);updateTrim();
 }
 function dragTrim(e){
   const scene=trimScene();if(!scene||!trimGesture)return;
   const r=trimBar.getBoundingClientRect(),t=scene.at+cap((e.clientX-r.left-trimGesture.offset)/Math.max(r.width,1),0,1)*length(scene.row);
   if(trimGesture.edge==='cursor')trimSeek(scene,t);else setTrimEdge(trimGesture.edge,t);
 }
 function previewTrim(){
   const scene=initTrim();if(!scene||!trimReady(scene,trimMarks.from,trimMarks.to))return;
   if(playing){stopPlayback();return;}
   trimSeek(scene,trimMarks.from);resumePlayback(trimMarks.to);
 }
 function updateTrim(){
   const scene=trimPanel.open?initTrim():trimScene(),from=trimMarks?.from,to=trimMarks?.to;
   const ready=!!trimMarks&&trimReady(scene,from,to),changed=ready&&(Math.abs(from-scene.at)>.001||Math.abs(to-scene.end)>.001);
   trimKeep.disabled=!changed;
   trimPreview.disabled=!ready;trimPreview.textContent=playing?'⏸ Pausar trecho':'▶ Ver trecho';
   trimClear.disabled=!ready||!changed;
   trimFrom.disabled=trimTo.disabled=trimLeft.disabled=trimRight.disabled=!ready;
   for(const button of trimNudges.children)button.disabled=!ready;
   trimTrackHint.hidden=!(p?.music||p?.layers.length);
   trimFrom.textContent='Início '+timecode(from??0);trimTo.textContent='Fim '+timecode(to??0);
   trimFrom.setAttribute('aria-pressed',String(trimEdge==='from'));trimTo.setAttribute('aria-pressed',String(trimEdge==='to'));
   const message=!scene?'Adicione uma cena para começar.':!ready?'Toque em Cortar para selecionar a cena.':
      'Cena '+(scene.i+1)+' · Duração do trecho: '+timecode(to-from);
   if(trimStatus.textContent!==message)trimStatus.textContent=message;
   const pct=t=>scene?(cap((t-scene.at)/Math.max(length(scene.row),.001),0,1)*100)+'%':'0%';
   trimFill.style.left=pct(from??scene?.at??0);trimFill.style.right=(100-parseFloat(pct(to??scene?.end??0)))+'%';
   trimFill.hidden=!ready;trimLeft.hidden=trimRight.hidden=!ready;
   trimLeft.style.left=pct(from??0);trimRight.style.left=pct(to??0);
   for(const [h,v] of [[trimLeft,from],[trimRight,to]]){
     h.setAttribute('aria-valuemin',String(scene?.at??0));h.setAttribute('aria-valuemax',String(scene?.end??0));
     h.setAttribute('aria-valuenow',String(v??0));h.setAttribute('aria-valuetext',timecode(v??0));
     h.dataset.active=String(h.dataset.edge===trimEdge);
   }
   trimCursor.style.left=pct(cursor);trimCursor.hidden=!scene||cursor<scene.at||cursor>scene.end;
 }
 async function keepTrim(){
   const scene=trimScene(),marks=trimMarks;
   if(!marks||!trimReady(scene,marks.from,marks.to))return;
   const start=round(scene.row.start+(marks.from-scene.at)*speed(scene.row));
   const end=round(scene.row.start+(marks.to-scene.at)*speed(scene.row));
   if(start===scene.row.start&&end===scene.row.end){status('O intervalo já é a cena inteira.');return;}
   const next={...scene.row,start,end};
   if(next.title){
     const remaining=round(Math.min((end-start)/speed(scene.row),next.title.duration-(marks.from-scene.at)));
     if(remaining>=.2)next.title={...next.title,duration:remaining};else delete next.title;
   }
   await edit(d=>{d.timeline[scene.i]=next;});
   trimMarks=null;selected={key:'timeline',i:scene.i};showAt(scene.at,true);reflectSelection();inspect();
   status('Intervalo mantido. Use Desfazer para voltar.');
 }
 function freeFrameScene(){
   if(!frameDraft||!p||frameDraft.id!==p.id||frameDraft.rev!==p.revision)return null;
   const scene=located(cursor);return scene?.i===frameDraft.i?scene:null;
 }
 function fitCrop(scene){
   const cr=outputFormats[p.format||'9:16'][1],sr=sourceRatio(scene.row,editedAssets.get('base')?.el);
   return {x:.5,y:.5,zoom:round(cap(Math.min(cr/sr,sr/cr),.25,1))};
 }
 function drawFreeFrame(scene){
   if(!frameDraft||!scene)return;
   const crop=frameDraft.crop;paintSceneFrame({...scene,row:{...scene.row,frameCrop:crop}});
   frameValue.textContent=Math.round(crop.zoom*100)+'%';frameSlider.value=String(Math.round(crop.zoom*100));
   if(frameSurface.parentElement!==screen)screen.append(frameSurface);
 }
 function resetFreeFrame(mode){
   const scene=freeFrameScene();if(!scene)return;
   frameDraft.crop=mode==='fit'?fitCrop(scene):{...frameDraft.crop,x:.5,y:.5};drawFreeFrame(scene);
 }
 function zoomFreeFrame(value,x=.5,y=.5){
   const scene=freeFrameScene();if(!scene)return;stopPlayback();
   frameDraft.crop=frameZoom(frameDraft.crop,outputFormats[p.format||'9:16'][1],sourceRatio(scene.row,editedAssets.get('base')?.el),value,x,y);drawFreeFrame(scene);
 }
 function closeFreeFrame(restore=true){
   frameDraft=null;framePointers.clear();framePanel.hidden=true;frameSurface.remove();
   if(restore&&p&&screen.dataset.mode==='timeline'){const scene=located(cursor);if(scene)paintSceneFrame(scene);}
 }
 async function saveFreeFrame(){
   const scene=freeFrameScene();if(!scene)return;
   const crop={...frameDraft.crop};closeFreeFrame(false);
   await edit(d=>{delete d.timeline[scene.i].frame;d.timeline[scene.i].frameCrop=crop});
   status('Enquadramento livre salvo nesta cena. Use Desfazer para voltar.');
 }
 function frameSceneAtCursor(){
   const scene=located(cursor);if(!scene)return;
   showTool(null);stopPlayback();selected={key:'timeline',i:scene.i};
   reflectSelection();inspect();showAt(cursor,true);
   const focus={left:[0,.5],right:[1,.5],top:[.5,0],bottom:[.5,1]}[scene.row.frame]||[.5,.5];
   const crop=scene.row.frameCrop?{...scene.row.frameCrop}:(!scene.row.frame||scene.row.frame==='fit'?fitCrop(scene):{x:focus[0],y:focus[1],zoom:scene.row.frame==='close'?1.16:1});
   frameDraft={id:p.id,rev:p.revision,i:scene.i,crop};framePanel.hidden=false;
   drawFreeFrame(scene);framePanel.scrollIntoView?.({block:'nearest'});status('Arraste ou use dois dedos na prévia; aplique para salvar.');
 }
 function splitAt(){
   stopPlayback();
   const point=cutPoint();
   if(!point)throw new Error('Toque dentro da cena: deixe pelo menos 0,2 s de cada lado do corte.');
   const {scene:s,t}=point;
   selected={key:'timeline',i:s.i+1};
   return edit(d=>{const continuation={...s.row,start:t};delete continuation.transition;
     if(continuation.title){
       const remaining=round(continuation.title.duration-(t-s.row.start)/speed(s.row));
       if(remaining>=.2)continuation.title={...continuation.title,duration:remaining};
       else delete continuation.title;
     }d.timeline.splice(s.i,1,{...s.row,end:t},continuation)});
 }
 function select(key,i,at){
   stopPlayback();if(frameDraft)closeFreeFrame(true);trimMarks=null;selected={key,i};showAt(at,true);reflectSelection();inspect();
 }
 function reflectSelection(){
   grid.querySelectorAll('.studio-block').forEach(el=>el.dataset.active=String(el.dataset.key===selected.key&&Number(el.dataset.index)===selected.i));
 }
 function drawTracks(){
   if(!p)return;
   const full=total(),w=Math.max(scroller.clientWidth||280,Math.ceil(full*16))*zoom;
   grid.style.width=w+'px';ruler.replaceChildren();seek.max=full;play.disabled=!full;updateCutAvailability();
   const step=[.5,1,2,5,10,15,30,60,120,180,300].find(s=>s*w/Math.max(full,.01)>=52)??300;
   for(let i=0;full&&i<=full;i+=step){
     const tick=node('span',timecode(i).replace(/\.0$/,''));tick.style.left=(i/full*100)+'%';ruler.append(tick);
   }
   const activeBeats=visibleBeats();
   beatAdd.disabled=!full;beatBack.disabled=beatNext.disabled=beatRemove.disabled=!activeBeats.length;
   beatCount.textContent=activeBeats.length+' marca(s)'; 
   for(const t of activeBeats){
     const mark=node('button',null,'studio-beat-pin');mark.type='button';
     mark.style.left=(t/Math.max(full,.01)*100)+'%';
     mark.title='Batida em '+timecode(t);mark.setAttribute('aria-label',mark.title);
     mark.onclick=e=>{e.stopPropagation();stopPlayback();showAt(t,true)};
     ruler.append(mark);
   }
   function drawLane(lane,rows,key){
     lane.replaceChildren();
     if(!rows.length)lane.append(node('span',key==='timeline'?'Adicione uma cena':key==='layers'?'Nenhuma sobreposição':'Sem trilha','studio-empty'));
     rows.forEach((row,i)=>{
       const at=positionAt(key,i), m=media(row.media), label=m?.label||'Mídia indisponível',
         prefix=key==='timeline'?'Cena '+(i+1):key==='layers'?'Sobreposição':'Trilha';
       const block=node('div',null,'studio-block studio-block-'+key);
       block.dataset.key=key;block.dataset.index=i;
       block.style.left=(at/Math.max(full,.01)*100)+'%';
       block.style.width=(length(row)/Math.max(full,.01)*100)+'%';
       const body=node('button',label,'studio-block-main');body.type='button';body.setAttribute('aria-label',prefix+': '+label);
       body.onclick=()=>select(key,i,at);block.append(body);
       bindDrag(body,block,row,key,i,at,'move');
       if(key!=='music'){
         for(const [mode,caption] of [['start','Aparar início'],['end','Aparar fim']]){
           const h=node('span',null,'studio-edge studio-edge-'+mode);h.setAttribute('aria-hidden','true');h.title=caption;block.append(h);bindDrag(h,block,row,key,i,at,mode);
         }
       }
       lane.append(block);
     });
   }
   drawLane(timelineList,p.timeline,'timeline');drawLane(layerList,p.layers,'layers');drawLane(audioList,p.music?[p.music]:[],'music');
   reflectSelection();
 }
 ruler.onclick=e=>{if(!total())return;stopPlayback();const r=grid.getBoundingClientRect();showAt((e.clientX-r.left)/r.width*total(),true)};
 function bindDrag(handle,block,row,key,i,at,mode){
   let gesture=null,didDrag=false, ignoreClickUntil=0;
   handle.addEventListener('click',e=>{if(performance.now()<ignoreClickUntil){e.preventDefault();e.stopImmediatePropagation()}},true);
   handle.onpointerdown=e=>{
     if(waiting||!e.isPrimary||e.button!==0||!total())return;
     didDrag=false;ignoreClickUntil=0;
     gesture={x:e.clientX,scroll:scroller.scrollLeft,w:grid.getBoundingClientRect().width,rev:p.revision,id:e.pointerId};
     handle.setPointerCapture(e.pointerId);
   };
   handle.onpointermove=e=>{
     if(!gesture||gesture.id!==e.pointerId)return;
     const px=e.clientX-gesture.x+scroller.scrollLeft-gesture.scroll;
     if(Math.abs(px)<4&&!didDrag)return;
     didDrag=true;block.classList.add('studio-grab');
     block.style.transform='translateX('+cap(px,-gesture.w,gesture.w)+'px)';
   };
   function finish(e,commit){
     const g=gesture;gesture=null;block.style.transform='';block.classList.remove('studio-grab');
     if(!g||!didDrag)return;
     didDrag=false;ignoreClickUntil=performance.now()+250;
     if(!commit||!p||p.revision!==g.rev)return;
     const px=e.clientX-g.x+scroller.scrollLeft-g.scroll, delta=round(px/g.w*total()), span=length(row);
     const m=media(row.media), max=m?.kind==='image'?15:m?.duration??row.end;
     selected={key,i};
     action(()=>{
       stopPlayback();
       if(mode==='start'||mode==='end'){
         const begin=key==='layers'?Math.max(0,row.start-at):0;
         const rate=key==='timeline'?speed(row):1;
         const end=key==='layers'?Math.min(max,row.start+total()-at):Math.min(max,row.end+(600-total())*rate);
         const value=mode==='start'?cap(row.start+delta*rate,begin,row.end-.2):cap(row.end+delta*rate,row.start+.2,end);
         return edit(d=>{d[key][i][mode]=round(value);if(mode==='start'&&key==='layers')d[key][i].at=round(at+value-row.start)});
       }
       if(key==='layers'||key==='music')return edit(d=>{const r=key==='music'?d.music:d.layers[i];r.at=round(cap(at+delta,0,Math.max(0,total()-span)))});
       const target=located(cap(at+span/2+delta,0,total()))?.i;
       if(target==null||target===i)return;
       selected.i=target;
       return edit(d=>d.timeline.splice(target,0,d.timeline.splice(i,1)[0]));
     });
   }
   handle.onpointerup=e=>finish(e,true);
   handle.onpointercancel=e=>finish(e,false);
 }
 function inspect(){
   info.replaceChildren();
   const {key,i}=selected, r=key==='music'?p.music:p[key][i];
   if(!r){info.append(node('p','Toque numa faixa para ajustar seus detalhes.'));return}
   const m=media(r.media), h=node('div',null,'studio-selection');
   h.append(node('strong',m?.label||'Mídia'),node('small',key==='timeline'?'Cena '+(i+1):key==='layers'?'Sobreposição':'Trilha'));
   const buttons=node('div',null,'studio-actions');
   if(key==='timeline'){
     const swap=(j)=>edit(d=>{[d.timeline[i],d.timeline[j]]=[d.timeline[j],d.timeline[i]];selected.i=j});
     if(i>0)buttons.append(btn('← Mover antes',()=>swap(i-1)));
     if(i+1<p.timeline.length)buttons.append(btn('Mover depois →',()=>swap(i+1)));
   }
   const fields=node('div',null,'studio-fields');
   const [a,first]=actionField('Início na mídia',r.start),[b,last]=actionField('Fim na mídia',r.end);
   fields.append(a,b);
   const [c,offset]=actionField('Posição no projeto',r.at??0);if(key!=='timeline')fields.append(c);
   fields.append(btn('Aplicar tempos',()=>edit(d=>{
     const row=key==='music'?d.music:d[key][i];
     if(!Number.isFinite(first.valueAsNumber)||!Number.isFinite(last.valueAsNumber)||
        (key!=='timeline'&&!Number.isFinite(offset.valueAsNumber)))throw new Error('Preencha os tempos antes de aplicar.');
     row.start=first.valueAsNumber;row.end=last.valueAsNumber;
     if(key!=='timeline')row.at=offset.valueAsNumber;
   })));
   const detail=node('details');detail.append(node('summary','Ajuste preciso'),fields);
   const remove=btn(key==='timeline'?'Remover este trecho':'Remover da montagem',()=>edit(d=>{if(key==='music')d.music=null;else d[key].splice(i,1)}),'btn studio-remove');
   if(key!=='timeline')buttons.append(remove);
   info.append(h);
   if(key==='timeline'){
     const framing=node('section',null,'studio-frame-tools'), frameTitle=node('strong','Enquadrar · Cena '+(i+1));
     const presets=node('div',null,'studio-frame-presets');
     presets.append(btn('Enquadrar livre na prévia',()=>{if(located(cursor)?.i!==i)showAt(positionAt('timeline',i),true);frameSceneAtCursor()},'btn primary'));
     const active=r.frameCrop?'manual':Object.hasOwn(sceneFrames,r.frame)?r.frame:'fit';
     const changeFrame=async mode=>{
       if(!Object.hasOwn(sceneFrames,mode))return;
       if(located(cursor)?.i!==i)showAt(positionAt('timeline',i),true);
       await edit(d=>{d.timeline[i].frame=mode;delete d.timeline[i].frameCrop});
     };
     for(const [caption,mode] of [['Sem cortar','fit'],['Preencher','center']]){
       const command=btn(caption,()=>changeFrame(mode),'btn');
       command.setAttribute('aria-pressed',String(mode==='fit'?active==='fit':active!=='fit'));
       presets.append(command);
     }
     const placement=node('label','Posição no quadro'), placePick=node('select');
     for(const [mode,caption] of Object.entries(sceneFrames)){const option=node('option',caption);option.value=mode;placePick.append(option);}
     if(active==='manual'){const saved=node('option','Manual salvo');saved.value='manual';placePick.append(saved);}
     placePick.value=active;placePick.onchange=()=>action(()=>changeFrame(placePick.value));
     const manual=node('details',null,'studio-manual-crop'),manualFields=node('div',null,'studio-crop-sliders');
     manual.append(node('summary','Zoom e posição manual'),
       node('p','Confira na prévia e toque em Aplicar. Sem cortar volta ao vídeo inteiro.','help'));
     const sliders={}, values=r.frameCrop||{zoom:1,x:.5,y:.5};
     const read=()=>({x:Number(sliders.x.value)/100,y:Number(sliders.y.value)/100,zoom:Number(sliders.zoom.value)/100});
     const showCrop=(crop)=>{
       stopPlayback();
       if(located(cursor)?.i!==i||screen.dataset.mode!=='timeline')showAt(positionAt('timeline',i),true);
       paintSceneFrame({i,row:{...r,frameCrop:crop}});
     };
     for(const [key,label,min,max] of [['zoom','Zoom',25,300],['x','Horizontal',0,100],['y','Vertical',0,100]]){
       const field=node('label',label),slider=node('input'),value=node('output');
       slider.type='range';slider.min=min;slider.max=max;slider.step=1;slider.value=String(Math.round(values[key]*100));
       sliders[key]=slider;value.textContent=slider.value+'%';
       slider.addEventListener('input',()=>{value.textContent=slider.value+'%';showCrop(read());});
       field.append(slider,value);manualFields.append(field);
     }
     let applied=false;
     manual.addEventListener('toggle',()=>{if(!manual.open&&!applied&&located(cursor)?.i===i)paintSceneFrame({i,row:r});});
     manual.append(manualFields,btn('Aplicar zoom e posição',async()=>{
       const crop=read();await edit(d=>{delete d.timeline[i].frame;d.timeline[i].frameCrop=crop});applied=true;
       status('Enquadramento manual salvo nesta cena.');
     },'btn primary'),btn('Ver enquadramento salvo',()=>{if(r.frameCrop)showCrop(r.frameCrop);else paintSceneFrame({i,row:r})},'btn'));
     placement.append(placePick);framing.append(frameTitle,presets,placement,manual);
     info.append(framing,remove);
     const advanced=node('details',null,'studio-advanced');advanced.open=sceneTuningOpen;
     advanced.addEventListener('toggle',()=>{sceneTuningOpen=advanced.open;});
     advanced.append(node('summary','Efeitos, título e ajustes da cena'));
     const controls=node('div',null,'studio-fx-controls');
     const field=(label,values,name,defaultValue)=>{
       const wrap=node('label',label), pick=node('select');
       for(const [value,caption] of Object.entries(values)){
         const o=node('option',Array.isArray(caption)?caption[0]:caption);o.value=value;pick.append(o);
       }
       pick.value=r[name]||defaultValue;
       pick.onchange=()=>action(()=>edit(d=>{d.timeline[i][name]=pick.value}));
       wrap.append(pick);controls.append(wrap);
     };
     const rateLabel=node('label','Velocidade da cena'), rateMenu=node('select');
     for(const n of [.5,1,1.5,2]){const opt=node('option',speeds[n]);opt.value=String(n);rateMenu.append(opt)}
     rateMenu.value=String(speed(r));rateMenu.onchange=()=>action(()=>edit(d=>{
       const row=d.timeline[i], rate=Number(rateMenu.value);
       if(rate===1)delete row.speed;else row.speed=rate;
     }));
     rateLabel.append(rateMenu);controls.append(rateLabel);
     const lookGroup=node('div',null,'studio-look-gallery');
     lookGroup.setAttribute('role','group');lookGroup.setAttribute('aria-label','Efeito na imagem');
     lookGroup.append(node('strong','Cor e acabamento','studio-look-heading'));
     const tiles=node('div',null,'studio-look-grid');
     const featured=['original','cinema','noir','pastel','detail','camcorder'];
     const order=[...featured,...Object.keys(looks).filter(k=>!featured.includes(k))];
     for(const key of order){
       const model=looks[key],current=(r.effect||'original')===key;
       const tile=btn('',()=>edit(d=>{if(key==='original')delete d.timeline[i].effect;else d.timeline[i].effect=key}),'studio-look-card');
       tile.setAttribute('aria-label',model[0]);tile.setAttribute('aria-pressed',String(current));
       const sample=node('span',null,'studio-look-sample');
       sample.setAttribute('aria-hidden','true');sample.style.filter=model[1];
       tile.append(sample,node('span',model[0],'studio-look-name'));
       tiles.append(tile);
     }
     lookGroup.append(tiles,node('small','Toque em um efeito para aplicar nesta cena. Original restaura as cores.'));
     controls.append(lookGroup);
     if(i>0)field('Transição entre cenas',transitions,'transition','cut');
     else controls.append(node('small','Adicione e selecione a segunda cena para escolher a transição entre as duas.'));
     controls.append(node('small','Na faixa Cenas. A transição mantém a duração e o áudio. As cores da prévia rápida são aproximadas.'));
     advanced.append(controls);
     const panel=node('details',null,'studio-title-editor');
     panel.open=Boolean(r.title);
     const line=node('label','Texto (até 32 caracteres)'), message=node('input');
     message.type='text';message.maxLength=32;message.placeholder='Ex.: O final surpreendeu';message.value=r.title?.text||'';
     line.append(message);
     const appearance=node('label','Cor do título'),color=node('select');
     for(const [value,caption] of [['gold','Amarelo'],['white','Branco']]){
       const option=node('option',caption);option.value=value;color.append(option);
     }
     color.value=r.title?.color||'gold';appearance.append(color);
     const [visible,seconds]=actionField('Duração (s)',r.title?.duration??3,.1);
     seconds.min=.2;seconds.max=10;
     const apply=btn('Aplicar título',async()=>{
       const text=message.value.trim();
       if(!text)throw new Error('Escreva um texto antes de aplicar o título.');
       if(!Number.isFinite(seconds.valueAsNumber)||!seconds.checkValidity())
         throw new Error('Use de 0,2 a 10 segundos para o título.');
       await edit(d=>{d.timeline[i].title={text,color:color.value,duration:seconds.valueAsNumber}});
       showAt(positionAt('timeline',i),true);
     });
     const actions=node('div',null,'studio-actions');
     actions.append(apply);
     if(r.title)actions.append(btn('Retirar título',()=>edit(d=>{delete d.timeline[i].title})));
     panel.append(node('summary','Título na tela'),line,appearance,visible,
       node('small','Aparece no centro, a partir do início da cena.'),actions);
     advanced.append(panel,detail,buttons);info.append(advanced);
   }
   if(key==='layers'){
     const area=node('div',null,'studio-placement-fields');
     const box=normalBox(r);
     const [lx,x]=actionField('Horizontal (%)',round(box.x*100),1);
     const [ly,y]=actionField('Vertical (%)',round(box.y*100),1);
     const [ls,size]=actionField('Tamanho (%)',round(box.size*100),1);
     x.max=y.max=size.max=100;size.min=10;
     area.append(lx,ly,ls);
     const persist=b=>edit(d=>Object.assign(d.layers[i],b));
     const fit=btn('Aplicar posição',()=>{
       if(![x,y,size].every(input=>input.value!==''&&input.checkValidity()))throw new Error('Use valores entre 0 e 100; tamanho mínimo de 10%.');
       return persist(normalBox({x:x.valueAsNumber/100,y:y.valueAsNumber/100,size:size.valueAsNumber/100}));
     });
     const preset=btn('Canto inferior direito',()=>persist({x:.64,y:.64,size:.32}));
     const reset=btn('Tela inteira',()=>edit(d=>{const row=d.layers[i];delete row.x;delete row.y;delete row.size}));
     const place=node('details',null,'studio-placement');
     place.append(node('summary','Posição e tamanho'),node('p','Arraste a borda verde na prévia ou use os valores abaixo.'),area,fit,preset,reset);
     info.append(place);
   }
   if(key!=='timeline')info.append(buttons,detail);
 }
 function addVisual(m,layer){
   if(layer&&!total())throw new Error('Adicione uma cena primeiro');
   const d=m.kind==='image'?3:m.duration;
   if((layer?Math.min(d,total()):Math.min(d,600-total()))<.2)throw new Error('Não há espaço para mais um trecho.');
   return edit(next=>{
     if(layer)next.layers.push({media:m.id,start:0,end:Math.min(3,d,total()),at:Math.min(cursor,Math.max(0,total()-Math.min(3,d,total()))),x:.64,y:.64,size:.32});
     else next.timeline.push({media:m.id,start:0,end:Math.min(d,600-total())});
   });
 }
 function musicFit(m){
   if(!p?.timeline.length)throw new Error('Adicione uma cena antes de colocar a trilha na linha do tempo.');
   const end=Math.floor((Math.min(m.duration,total())+.0000001)*1000)/1000;
   if(!Number.isFinite(end)||end<.2)throw new Error('A cena ou trilha é curta demais para encaixar a música.');
   return {media:m.id,start:0,end,at:0,volume:.25};
 }
 async function useMusic(m){
   const next=musicFit(m);
   if(p.music?.media===m.id){status('Esta trilha já está na linha do tempo.');return;}
   await edit(d=>{d.music=next});
   status('Trilha adicionada à linha do tempo.');
 }
 async function addCatalogTrack(t,note){
   if(!p)return;
   const say=text=>{note.textContent=text;status(text)};
   try{
     const ext=String(t.preview||'').split('.').at(-1).toLowerCase();
     const label=t.title+' - '+t.artist+' (CC0).'+ext;
     let m=p.media.find(m=>m.kind==='audio'&&m.label===label);
     if(!m){
       say('Baixando a trilha…');
       const known=new Set(p.media.map(m=>m.id));
       const fresh=await api(path('/music'),'POST',{id:t.id});
       m=fresh.media.find(m=>m.kind==='audio'&&!known.has(m.id));
       p=fresh;
       if(!m||!p.timeline.length){draw();}
     }
     if(!m)throw new Error('A trilha não apareceu nas mídias do projeto.');
     if(!p.timeline.length){say('Trilha salva em Mídias. Adicione uma cena antes de colocá-la na linha do tempo.');return;}
     if(p.music?.media===m.id){say('Esta trilha já está na linha do tempo.');return;}
     await useMusic(m);
     say('Trilha adicionada à linha do tempo.');
   }catch(e){say(e.message||'Não foi possível adicionar a trilha.');}
 }
 function draw(){
   if(!p)return;
   $('studioWork').hidden=false;$('studioPicker').hidden=true;$('studioProjectName').textContent=p.title;
   $('studioLength').textContent=pretty(total())+' · '+p.timeline.length+' cena(s)';
   if(p.timeline.length&&selected.key==='timeline'&&!p.timeline[selected.i])selected.i=p.timeline.length-1;
   const format=Object.hasOwn(outputFormats,p.format)?p.format:'9:16';
   formatPick.value=format;qualityPick.value=String(p.resolution||720);
   screen.style.setProperty('--studio-ratio',outputFormats[format][1]);
   drawTracks();inspect();showAt(cursor,true);
   $('studioUndo').disabled=!undo.length;redoButton.disabled=!redo.length;
   const lib=$('studioMedia');lib.replaceChildren();
   for(const m of p.media){
     const row=node('article',null,'studio-card');
     row.append(node('strong',m.label),btn(m.kind==='audio'?'Ouvir':'Ver',()=>see(m)));
     if(m.kind==='audio')row.append(btn(p.music?.media===m.id?'Trilha atual':'Adicionar à montagem',()=>useMusic(m)));
     else row.append(btn('Adicionar cena',()=>addVisual(m,false)),btn('Sobrepor',()=>addVisual(m,true)));
     lib.append(row);
   }
   const mix=$('studioMix');mix.replaceChildren();
   const [v,voice]=actionField('Som do vídeo (0–1)',p.voice,.05);voice.max=1;mix.append(v);
   if(p.music){
     mix.append(node('strong',media(p.music.media).label));
     const [av,a]=actionField('Início da trilha',p.music.start),[bv,b]=actionField('Fim da trilha',p.music.end),
       [ov,o]=actionField('Entrada no vídeo',p.music.at),[mv,m]=actionField('Volume da trilha (0–1)',p.music.volume,.05);
     const [fi,fadeIn]=actionField('Entrada suave (s)',p.music.fade_in??0,.1);
     const [fo,fadeOut]=actionField('Saída suave (s)',p.music.fade_out??0,.1);
     fadeIn.max=5;fadeOut.max=5;m.max=1;
     mix.append(av,bv,ov,mv,fi,fo,btn('Aplicar volumes e trilha',()=>edit(d=>{
       if(!fadeIn.checkValidity()||!fadeOut.checkValidity()||!Number.isFinite(fadeIn.valueAsNumber)||!Number.isFinite(fadeOut.valueAsNumber))
         throw new Error('Informe de 0 a 5 segundos para cada transição da trilha.');
       d.voice=voice.valueAsNumber;
       Object.assign(d.music,{start:a.valueAsNumber,end:b.valueAsNumber,at:o.valueAsNumber,volume:m.valueAsNumber,fade_in:fadeIn.valueAsNumber,fade_out:fadeOut.valueAsNumber});
     })),btn('Retirar trilha',()=>edit(d=>d.music=null)));
     mix.append(node('small','0 s desativa. Cada transição usa no máximo metade da duração do trecho.'));
   }else mix.append(btn('Aplicar volume',()=>edit(d=>d.voice=voice.valueAsNumber)));
   $('studioHints').replaceChildren();
   const dl=$('studioDownload'),share=$('studioShareExport');
   if(!dl.hidden&&dl.dataset.revision!==String(p.revision)){
     dl.textContent='Baixar MP4 anterior';share.hidden=true;share.onclick=null;
   }
 }
 async function open(job){
   if(frameDraft)closeFreeFrame(false);p=job;trimMarks=null;trimPanel.open=job.timeline.length===1;restoreBeats();undo=[];redo=[];suggestion=null;cursor=0;zoom=1;selected={key:'timeline',i:0};clearTimeout(watch);clearMonitor();screen.dataset.mode='';
   stateRow.prepend(statusLine);meter.hidden=true;panel.open=!job.timeline.length;
   hideExportActions();draw();

   status('Rascunho salvo');
   const q=await api(path('/export'));
   if(q.state==='running'||q.state==='queued')await watchRender('export',job.id);
   else if(q.download)download(q.revision,q.share_id);
 }
 async function list(){
   if(p)return;
   const data=await api(base),dest=$('studioProjects');
   dest.replaceChildren();dest.classList.add('studio-draft-list');
   if(!data.projects.length)dest.append(node('p','Sem rascunhos. Toque em Novo projeto para começar.','studio-draft-empty'));
   for(const x of data.projects){
     const row=node('article',null,'studio-draft');
     const line=node('div',null,'studio-draft-line'),copy=node('div',null,'studio-draft-copy');
     const title=x.title||'Projeto sem título',openDraft=btn(title,async()=>open(await api(base+'/'+x.id)),'studio-draft-name');
     const scenes=x.timeline?.length,files=x.media?.length;
     const state=scenes==null||files==null?'':' · '+scenes+' cena(s) · '+files+' arquivo(s)';
     copy.append(openDraft,node('small','#'+x.id.slice(-6)+state));
     const confirm=node('details',null,'studio-draft-delete'),summary=node('summary','Excluir');
     summary.setAttribute('aria-label','Excluir rascunho '+title);
     const box=node('div',null,'studio-draft-confirm');
     box.append(node('p','Excluir este rascunho? O arquivo original do celular, os cortes e os vídeos já exportados ficam intactos.'));
     const actions=node('div',null,'studio-import-actions');
     actions.append(btn('Cancelar',()=>{confirm.open=false}),btn('Excluir rascunho',async()=>{
       await api(base+'/'+x.id+'/delete','POST',{});
       await list();status('Rascunho excluído.');
     },'btn danger'));
     box.append(actions);confirm.append(summary,box);
     line.append(copy,confirm);row.append(line);dest.append(row);
   }
 }
 $('studioBack').onclick=()=>action(async()=>{
   stopCatalogPlayback();clearTimeout(watch);clearMonitor();p=null;statusAnchor.after(statusLine);
   $('studioWork').hidden=true;$('studioPicker').hidden=false;await list();
 });
 $('studioNew').onclick=()=>action(async()=>open(await api(base,'POST',{title:$('studioTitle').value})));
 const upload=async(input)=>{
   if(!p||!input.files?.length)return;
   let done=0;
   try{
     for(const f of Array.from(input.files)){
       status('Importando '+f.name+'…');
       p=await api(path('/media?name='+encodeURIComponent(f.name)),'POST',f);done++;
     }
     status(done===1?'1 mídia importada':done+' mídias importadas');
   }finally{input.value='';if(done)draw()}
 };
 rawFile.onchange=()=>action(()=>upload(rawFile));
 gallery.onchange=()=>action(()=>upload(gallery));
 async function historyStep(from,to,message){
   if(!from.length)return;
   const saved=from.at(-1), before=state();
   stopPlayback();
   const fresh=await api(path('/save'),'POST',{revision:p.revision,...saved});
   from.pop();to.push(before);p=fresh;suggestion=null;draw();status(message);
 }
 $('studioUndo').onclick=()=>action(()=>historyStep(undo,redo,'Última mudança desfeita'));
 function peek(s,m){
   clearMonitor();screen.dataset.mode='suggestion';
   const wrap=node('div',null,'studio-suggestion-preview');
   const label=node('p','Proposta: '+pretty(s.at)+' até '+pretty(s.at+length(s)));
   if(m.kind==='image'){const img=node('img');img.src=path('/media/'+m.id);img.alt=m.label;wrap.append(img)}
   else{const v=node('video');v.src=path('/media/'+m.id);v.controls=true;v.muted=true;v.playsInline=true;v.onloadedmetadata=()=>{v.currentTime=s.start};v.ontimeupdate=()=>{if(v.currentTime>=s.end)v.pause()};wrap.append(v)}
   wrap.append(label);screen.replaceChildren(wrap);
 }
 $('studioSuggest').onclick=()=>action(async()=>{
   const revision=p.revision,res=await api(path('/assist')),root=$('studioHints');
   root.replaceChildren();
   if(!res.suggestions.length)root.append(node('p','Importe uma imagem ou vídeo de apoio que ainda não esteja na montagem.'));
   for(const s of res.suggestions){
     const row=node('article',null,'studio-card'),m=media(s.media);
     row.append(node('strong',pretty(s.at)+' · '+m.label),node('p',s.label),btn('Prévia da sugestão',()=>peek(s,m)),btn('Aceitar',()=>{
       if(p.revision!==revision)throw new Error('Atualize as sugestões após editar');
       return edit(d=>d.layers.push({media:s.media,start:s.start,end:s.end,at:s.at}));
     }));
     root.append(row);
   }
 });
 function hideExportActions(){
   const a=$('studioDownload'),share=$('studioShareExport');
   exportPanel.hidden=true;a.hidden=true;share.hidden=true;a.onclick=null;share.onclick=null;
   delete a.dataset.revision;
 }
 function download(rev,alias){
   const a=$('studioDownload'),share=$('studioShareExport'),ok=/^[a-f0-9]{32}$/.test(alias||''),current=rev===p.revision,id=p.id;
   a.href=path('/result');a.dataset.revision=String(rev);a.textContent=current?'Baixar MP4':'Baixar MP4 anterior';a.hidden=false;
   a.onclick=ok&&window.CortaLiveAndroid?.downloadClip?e=>{e.preventDefault();window.CortaLiveAndroid.downloadClip(alias)}:null;
   share.hidden=!(ok&&current);
   share.onclick=share.hidden?null:()=>{
     if(!p||p.id!==id||p.revision!==rev||share.hidden)return;
     if(window.CortaLiveAndroid?.shareClip)window.CortaLiveAndroid.shareClip(alias);
     else notify('Baixe o arquivo MP4 para compartilhar.');
   };
   exportPanel.hidden=false;
 }
 async function generate(kind){
   stopPlayback();clearTimeout(watch);const id=p.id;
   status(kind==='preview'?'Preparando prévia renderizada…':'Preparando exportação…');
   meter.hidden=false;meter.removeAttribute('value');
   if(kind==='export')hideExportActions();
   try{await api(path('/'+kind),'POST',{})}catch(e){meter.hidden=true;throw e}
   await watchRender(kind,id);
 }
 async function watchRender(kind,id){
   const poll=async()=>{
     if(!p||p.id!==id)return;
     try{
       const q=await api(base+'/'+id+'/'+kind);
       if(!p||p.id!==id)return;
       if(q.state==='running'||q.state==='queued'){
         meter.hidden=false;
         const n=q.progress;
         if(typeof n==='number'&&Number.isFinite(n)&&n>=0&&n<=100)meter.value=n;else meter.removeAttribute('value');
         status((q.state==='queued'?'Na fila':kind==='preview'?'Montando prévia':'Exportando')+(meter.hasAttribute('value')?' · '+n+'%':''));
         watch=setTimeout(poll,1200);
       }
       else if(q.state==='done'){
         meter.hidden=true;status(kind==='preview'?'Prévia pronta':'MP4 exportado');
         clearMonitor();screen.dataset.mode='render';
         const v=node('video');v.src=path(kind==='preview'?'/preview-result':'/result')+'?r='+q.revision;v.controls=true;v.playsInline=true;$('studioScreen').replaceChildren(v);
         if(kind==='export')download(q.revision,q.share_id);
       }else {meter.hidden=true;status(q.error||'Não terminou. Tente novamente.')}
     }catch(e){meter.hidden=true;status(e.message)}
   };
   await poll();
 }
 $('studioPreview').onclick=()=>action(()=>generate('preview'));$('studioExport').onclick=()=>action(()=>generate('export'));
 let tracks=null, catalogPlayback=null;
 function catalogAudioURL(value){
   try{
     const u=new URL(value);
     if(u.protocol!=='https:'||u.username||u.password||u.port||u.search||u.hash)return null;
     const path=decodeURIComponent(u.pathname), parts=path.split('/');
     if(parts.some(p=>p==='.'||p==='..')||path.includes('\\')||/[\u0000-\u001f\u007f]/.test(path)||!/\.(ogg|mp3)$/i.test(path))return null;
     if(u.hostname==='upload.wikimedia.org'&&parts.length===6&&/^\/wikipedia\/commons\/[a-f0-9]\/[a-f0-9]{2}\//i.test(path))return u.href;
     if(u.hostname==='opengameart.org'&&parts.length===5&&/^\/sites\/default\/files\//.test(path))return u.href;
   }catch(_){}
   return null;
 }
 function stopCatalogPlayback(){
   if(!catalogPlayback)return;
   const {audio,wrap,button}=catalogPlayback;
   catalogPlayback=null;
   audio.pause(); audio.removeAttribute('src'); audio.load(); wrap.remove();
   button.textContent='Ouvir aqui';button.setAttribute('aria-expanded','false');
 }
 function openCatalogPlayback(card,button,title,src){
   const same=catalogPlayback?.button===button;
   stopCatalogPlayback();
   if(same||!src)return;
   stopPlayback();
   const wrap=node('div',null,'studio-track-player');
   const audio=node('audio');
   const message=node('p','Carregando a trilha…','studio-track-message');
   message.setAttribute('role','status');
   audio.controls=true;audio.preload='metadata';audio.setAttribute('aria-label','Ouvir '+title);
   wrap.append(audio,message);card.append(wrap);
   catalogPlayback={audio,wrap,button};
   button.textContent='Fechar player';button.setAttribute('aria-expanded','true');
   const say=text=>{if(catalogPlayback?.audio===audio)message.textContent=text;};
   audio.addEventListener('playing',()=>say(''));
   audio.addEventListener('loadedmetadata',()=>say(''));
   audio.addEventListener('error',()=>say('A trilha não carregou. Feche o player e tente de novo.'));
   audio.src=src;
   const maybePlay=audio.play();
   if(maybePlay?.catch)maybePlay.catch(error=>{
     if(error?.name==='AbortError')return;
     say(error?.name==='NotAllowedError'?'Toque em reproduzir no player.':'A trilha não carregou. Feche o player e tente de novo.');
   });
 }
 async function catalog(){
   if(!tracks)tracks=(await api('/api/studio/music')).tracks;
   if(!$('studioCatalog').open)return;
   stopCatalogPlayback();
   const q=$('studioMusicSearch').value.trim().toLowerCase(),box=$('studioCatalogItems');box.replaceChildren();
   const filtered=tracks.filter(t=>[t.title,t.artist,t.style].join(' ').toLowerCase().includes(q));
   if(!filtered.length)box.append(node('p','Nenhuma trilha nessa busca.'));
   for(const t of filtered){
     const card=node('article',null,'studio-card studio-track');
     const src=catalogAudioURL(t.preview);
     const listen=btn('Ouvir aqui',()=>openCatalogPlayback(card,listen,t.title,src));
     listen.disabled=!src;listen.setAttribute('aria-expanded','false');
     const controls=node('div',null,'studio-track-controls');
     const note=node('p',null,'studio-track-message');note.setAttribute('role','status');
     controls.append(listen,btn('Adicionar à montagem',()=>addCatalogTrack(t,note)));
     card.append(node('strong',t.title+' · '+t.artist),node('p',t.style),node('p','Licença: '+t.license,'studio-track-license'),controls,note);
     if(!src)card.append(node('p','Prévia indisponível para esta trilha.','studio-track-message'));
     box.append(card);
   }
 }
 $('studioMusicSearch').oninput=()=>action(catalog);
 $('studioCatalog').ontoggle=()=>{if($('studioCatalog').open)action(catalog);else stopCatalogPlayback();};
 $('studioScreen').addEventListener('play',stopCatalogPlayback,true);
 document.addEventListener('visibilitychange',()=>{if(document.hidden){stopCatalogPlayback();stopPlayback();}});
 $('studioChooseClip').onclick=()=>{tab('clips');notify('Escolha um clipe e toque em Editar no Studio.');};
 window.CortaLiveStudio={enter:()=>action(list),from:clip=>action(async()=>{
   status('Copiando o clipe pro Studio…');
   notify('Abrindo o clipe no Studio. O original será preservado.');
   try{
     const job=await api(base+'/from/'+clip.id,'POST',{});
     closeClipPlayer();tab('studio');await open(job);
     window.scrollTo(0,0);
   }catch(e){notify('Não foi possível abrir o clipe no Studio: '+e.message,true);throw e;}
 }),leave:()=>{stopCatalogPlayback();stopPlayback();}};
})();

