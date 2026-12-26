const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
class Element{
 constructor(tag,text=''){
  this.tagName=tag; this._text=text; this.children=[];this.dataset={};this.style={setProperty(k,v){this[k]=v}};this.attrs={};
  this.className=''; this.hidden=false;this.value='';this.readyState=4;this.paused=true;
  this.clientWidth=280;this.classList={add:x=>{this.className+=(this.className?' ':'')+x},remove:x=>{this.className=this.className.split(' ').filter(y=>y!==x).join(' ')}};}
 get textContent(){return this._text+this.children.map(x=>x.textContent).join('')}
 set textContent(text){this._text=text;this.replaceChildren()}
 _add(x,i){if(x.parentElement)x.remove();this.children.splice(i,0,x);x.parentElement=this;}
 append(...xs){for(let x of xs)this._add(x,this.children.length);}
 prepend(...xs){for(let x of xs.reverse())this._add(x,0);}
 replaceChildren(...xs){for(let el of [...this.children])el.remove();this.append(...xs);}
 before(x){this.parentElement._add(x,this.parentElement.children.indexOf(this));}
 after(x){this.parentElement._add(x,this.parentElement.children.indexOf(this)+1);}
 remove(){if(this.parentElement){this.parentElement.children.splice(this.parentElement.children.indexOf(this),1);this.parentElement=null}}
 setAttribute(k,v){this.attrs[k]=v} removeAttribute(k){delete this.attrs[k]} hasAttribute(k){return Object.hasOwn(this.attrs,k)}
 matches(s){return s==='[data-mode="timeline"]'?this.dataset.mode==='timeline':s[0]==='.'?this.className.split(' ').includes(s.slice(1)):s.split(',').includes(this.tagName)}
 querySelectorAll(s){return this.children.flatMap(x=>[...(x.matches(s)?[x]:[]),...x.querySelectorAll(s)])}
 querySelector(s){return this.querySelectorAll(s)[0]||null}
 pause(){this.paused=true} play(){this.paused=false;return Promise.resolve()}
 addEventListener(k,f){(this.listeners??={})[k]=f}
 insertBefore(x,b){this._add(x,this.children.indexOf(b))}
 getBoundingClientRect(){return {left:0,width:200}}
 setPointerCapture(){}
 closest(sel){return this.matches(sel)?this:this.parentElement?.closest(sel)||null}
}
const ids=[
'studioStatus','studioWork','studioScreen','studioTimeline','studioLayers','studioMix','studioBack',
'studioProjectName','studioUndo','studioLength','studioExport','studioFile','studioMedia','studioCatalog',
'studioSuggest','studioHints','studioPreview','studioDownload','studioPicker','studioProjects',
'studioNew','studioTitle','studioCatalogItems','studioMusicSearch','studioShareExport','studioChooseClip'
];
const root=new Element('main'), els={};
for(const id of ids){els[id]=new Element('div');root.append(els[id])}
for(const child of ['studioPreview','studioTimeline','studioFile']){
 const group=new Element('div');root.append(group);group.append(els[child]);if(child==='studioPreview')group.append(els.studioDownload,els.studioShareExport);
}

let project={id:'a'.repeat(32),title:'Descartável',revision:1,voice:1,music:null,layers:[],media:[{id:'x',kind:'video',label:'Teste',duration:4}],timeline:[{media:'x',start:0,end:4}]};
let exportInfo={},calls=[], writes=0,finishOnRead=false;
const fakeFetch=async(path,req)=>{
 let res;
 if(path==='/api/studio/projects')res={projects:[project]};
 else if(path.endsWith('/export')){
   if(req.method==='POST')exportInfo={state:'done',download:true,revision:project.revision,share_id:'b'.repeat(32)};
   if(finishOnRead&&req.method==='GET'){res={...exportInfo};exportInfo={...exportInfo,state:'done',download:true};finishOnRead=false;}else res=exportInfo;
 }else if(path.endsWith('/save')){
   const changes=JSON.parse(req.body);writes++;project={...project,...changes,revision:project.revision+1};res=project;
 }else res=project;
 return {ok:true,json:async()=>structuredClone(res)};
};
Element.prototype.scrollIntoView=function(){this.scrolled=true};
const document={getElementById:id=>els[id],createComment:()=>new Element('comment'),createElement:t=>new Element(t),addEventListener(){}};
const scope={Blob,document,window:{CortaLiveAndroid:{shareClip:id=>calls.push(id)}},fetch:fakeFetch,requestAnimationFrame(){return 1},cancelAnimationFrame(){},structuredClone,clearTimeout,setTimeout,performance,localStorage:{getItem:()=>null}};
vm.runInNewContext(fs.readFileSync(process.argv[2]||__dirname+'/../web/studio.js','utf8'),scope);
const byButton=(r,text)=>r.querySelectorAll('button').find(e=>e.textContent===text);
(async()=>{
 await scope.window.CortaLiveStudio.enter();
 await byButton(els.studioProjects,'Descartável').onclick();
 const share=els.studioShareExport, d=els.studioDownload;
 assert.equal(share.hidden,true,'no share before export');
 await els.studioExport.onclick();
 assert.equal(share.hidden,false,'finished current export must show share');
 share.onclick();assert.deepEqual(calls,['b'.repeat(32)],'native must get exported alias');
 const monitor=els.studioWork.querySelector('.studio-monitor');
 assert.equal(share.parentElement,monitor.children[1],'share immediately below preview, before trim or output settings');
 const trim=els.studioWork.querySelector('.studio-quick-trim');
 const bar=trim.querySelector('.studio-quick-trim-range'),left=trim.querySelector('.studio-trim-start');
 const e={isPrimary:true,button:0,pointerId:1,target:left,clientX:0,preventDefault(){}};
 bar.listeners.pointerdown(e);bar.listeners.pointermove({...e,clientX:100});bar.listeners.pointerup({...e,clientX:100});
 await byButton(trim,'Aplicar corte').onclick();
 assert.equal(writes,1);assert.equal(share.hidden,true,'stale share hidden after edit');
 assert.equal(d.textContent,'Baixar MP4 anterior');
 await els.studioExport.onclick();
 assert.equal(share.hidden,false,'fresh export returns share');
 share.onclick(); assert.equal(calls.length,2);
 await els.studioBack.onclick();
 exportInfo={...exportInfo,state:'running',download:false};finishOnRead=true;
 await byButton(els.studioProjects,'Descartável').onclick();
 assert.equal(share.hidden,false,'reopening in-progress export continues polling and shows completed share');
 share.onclick();assert.equal(calls.length,3);
 console.log('Studio share button visibility, native alias, and revision tests passed');
})().catch(e=>{console.error(e);process.exit(1)});
