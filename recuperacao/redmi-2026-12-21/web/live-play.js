(function(root){
 'use strict';
 function qualityPath(job,origin){
  return origin==='http://127.0.0.1:8766'&&job.platform==='kick'&&
    ['CAPTURING','RECONNECTING'].includes(job.state)&&/^[a-f0-9]{32}$/.test(job.id)?
      '/api/live-source/'+job.id+'/index.m3u8':null;
 }
 function choices(levels){
  return levels.map((l,index)=>({height:Number(l.height),index})).filter(l=>l.height>0)
   .sort((a,b)=>b.height-a.height).filter((l,i,all)=>i===0||l.height!==all[i-1].height);
 }
 if(typeof module==='object'&&module.exports)module.exports={qualityPath,choices};
 if(!root)return;
 let library;
 function hlsLibrary(){
  if(root.Hls)return Promise.resolve(root.Hls);
  if(!library)library=new Promise((resolve,reject)=>{
   const script=document.createElement('script');
   script.src='/hls.light.min.js?v=1.6.16';
   script.onload=()=>root.Hls?resolve(root.Hls):reject(new Error('HLS indisponível'));
   script.onerror=()=>{script.remove();library=null;reject(new Error('HLS indisponível'));};
   document.head.append(script);
  });
  return library;
 }
 function play(holder,job,fallback,onFallback){
  const publicOnly=location.origin==='http://127.0.0.1:8766'&&typeof job.publicSlug==='string'&&/^[a-z0-9_-]{1,25}$/.test(job.publicSlug);
  const url=publicOnly?'/api/kick/oauth/watch/'+job.publicSlug+'/qualities.m3u8':qualityPath(job,location.origin);
  if(!url){fallback();return;}
  let route=0,player=null,closed=false,timer,run=0,video,badge,selection,manualHeight=0,playedHeight=0,qualityReadout=null;
  function markQuality(){
   if(!qualityReadout)return;
   const label=manualHeight&&playedHeight!==manualHeight
     ?'Ajustando para '+manualHeight+'p…'
     :playedHeight?'Em reprodução: '+playedHeight+'p':'Carregando…';
   if(qualityReadout.textContent!==label)qualityReadout.textContent=label;
  }
  const track=(seconds)=>{clearTimeout(timer);timer=setTimeout(fail,seconds*1000);};
  function discard(){
   ++run;clearTimeout(timer);
   if(player){player.destroy();player=null;}
   selection?.remove();selection=null;qualityReadout=null;playedHeight=0;
   if(video){video.pause();video.removeAttribute('src');video.load();}
   badge?.remove();
  }
  function dispose(){
   if(closed)return;
   closed=true;discard();
   delete holder.liveSourceDispose;
  }
  holder.liveSourceDispose=dispose;
  function fail(){
   if(closed||!holder.contains(video))return;
   if(route<(publicOnly?0:2)){route++;discard();start();return;}
   dispose();onFallback();fallback();
  }
  function mountChoices(levels){
   const list=choices(levels);
   if(!list.length)throw new Error('Nenhuma qualidade disponível');
   const wrap=document.createElement('div'), select=document.createElement('select');
   wrap.className='live-quality-control';const caption=document.createElement('span');caption.className='live-quality-caption';caption.textContent='Qualidade';
   select.setAttribute('aria-label','Qualidade da live');
   select.add(new Option('Automática','-1'));
   for(const {height,index} of list)select.add(new Option(height+'p',String(index)));
   const selected=list.find(x=>x.height===manualHeight);
   const first=selected?selected.index:-1;
   select.value=String(first);
   select.addEventListener('change',()=>{
    if(!player)return;
    const value=Number(select.value);
    if(value!==-1&&!list.some(x=>x.index===value))return;
    manualHeight=list.find(x=>x.index===value)?.height||0;
    player.loadLevel=value;
    markQuality();
    if(video.paused)video.play()?.catch(()=>{});
   });
   const live=document.createElement('button');
   live.type='button';live.className='btn';live.textContent='Ir ao vivo';
   live.addEventListener('click',()=>{
    const pos=player?.liveSyncPosition;
    if(Number.isFinite(pos)&&video){video.currentTime=pos;video.play()?.catch(()=>{});}
   });
   qualityReadout=document.createElement('small');
   qualityReadout.className='live-quality-readout';
   qualityReadout.setAttribute('role','status');
   wrap.append(caption,select,live,qualityReadout);holder.after(wrap);selection=wrap;
   badge.hidden=true;markQuality();
   return first;
  }
  function start(){
   const generation=++run;
   const original=route===2;let mediaRetries=0;
   const node=video=document.createElement('video');
   badge=document.createElement('span');badge.className='live-source-label';
   badge.textContent=original?'Carregando da VPS…':'Carregando live…';
   node.controls=true;node.playsInline=true;node.setAttribute('aria-label','Player interno da live');
   if(node.controlsList)node.controlsList.add('nofullscreen');
   const close=holder.querySelector('.live-wide-close');
   holder.replaceChildren(node,badge);if(close)holder.append(close);
   track(original?25:route===0?12:18);
   const begin=()=>node.play()?.catch(()=>{});
   const failCurrent=()=>{if(generation===run)fail();};
   function update(){
    if(generation!==run||!node.videoHeight)return;
    clearTimeout(timer);
    if(!qualityReadout)badge.textContent=(original?'Original · ':'Ao vivo · ')+node.videoHeight+'p';
   }
   node.addEventListener('loadedmetadata',update);node.addEventListener('resize',update);node.addEventListener('error',failCurrent);
   hlsLibrary().then(Hls=>{
    if(closed||generation!==run)return;
    if(Hls.isSupported()){
     player=new Hls(Object.assign({enableWorker:true,autoStartLoad:false,maxBufferLength:35,backBufferLength:20,maxLiveSyncPlaybackRate:1.10},
      original?{liveSyncDuration:15,liveMaxLatencyDuration:55}:{liveSyncDurationCount:4,liveMaxLatencyDurationCount:10,maxBufferLength:10,maxMaxBufferLength:12,abrEwmaDefaultEstimate:1300000}));
     player.on(Hls.Events.ERROR,(_,data)=>{
      if(generation!==run||!data.fatal)return;
      if(Hls.ErrorTypes&&data.type===Hls.ErrorTypes.MEDIA_ERROR&&mediaRetries++===0){
       try{player.recoverMediaError();return;}catch(_){}
      }
      failCurrent();
     });
     player.on(Hls.Events.LEVEL_SWITCHED,(_,data)=>{
      if(closed||generation!==run||original)return;
      const height=Number(player.levels[data.level]?.height);
      if(height>0){playedHeight=height;markQuality();}
     });
     player.on(Hls.Events.MANIFEST_PARSED,(_,data)=>{
      if(closed||generation!==run)return;
      try{
       if(!original){
        const first=mountChoices(data.levels);
        player.startLevel=first;player.loadLevel=first;
       }
       player.startLoad(-1);begin();
      }catch(_){failCurrent();}
     });
     player.loadSource(publicOnly||original?url:url.replace('/index.m3u8',route===0?'/direct/qualities.m3u8':'/qualities.m3u8'));player.attachMedia(node);
    }else if(original&&node.canPlayType('application/vnd.apple.mpegurl')){
     node.src=url;begin();
    }else failCurrent();
   }).catch(failCurrent);
  }
  start();
 }
 root.CortaLiveLiveQuality={qualityPath,play};
})(typeof window==='undefined'?null:window);
