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
 getBoundingClientRect(){return {left:0,top:0,width:200,height:200}}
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
 const group=new Element('div');root.append(group);group.append(els[child]);if(child==='studioPreview')group.append(els.studioDownload);
}
let project={
 id:'p',title:'Descartável',revision:1,voice:1,music:{media:'a',start:0,end:4,at:0,volume:.25},layers:[],
 media:[{id:'a',kind:'audio',label:'Trilha',duration:4},{id:'x',kind:'video',label:'Primeira',duration:2,width:720,height:1280},{id:'y',kind:'video',label:'Segunda',duration:2}],
 timeline:[{media:'x',start:0,end:2,speed:.5,title:{text:'Abertura',duration:.6}},{media:'y',start:0,end:2}]
};
project.id='a'.repeat(32);
const writes=[];
const fakeFetch=async(path,req)=>{
 let res;
 if(path==='/api/studio/projects')res={projects:[project]};
 else if(path.endsWith('/export'))res={};
 else if(path.endsWith('/save')){
   const changes=JSON.parse(req.body);writes.push(changes);
   project={...project,...changes,revision:project.revision+1};res=project;
 }else res=project;
 return {ok:true,json:async()=>structuredClone(res)};
};
Element.prototype.scrollIntoView=function(){this.scrolled=true};
const document={getElementById:id=>els[id],createComment:()=>new Element('comment'),createElement:t=>new Element(t),addEventListener(){}};
let tick;const scope={Blob,document,window:{},fetch:fakeFetch,requestAnimationFrame(f){tick=f;return 1},cancelAnimationFrame(){tick=null},structuredClone,clearTimeout,performance,localStorage:{getItem:()=>null}};
vm.runInNewContext(fs.readFileSync(process.argv[2]||__dirname+'/../web/studio.js','utf8'),scope);
const byButton=(r,text)=>r.querySelectorAll('button').find(e=>e.textContent===text);


(async()=>{
 await scope.window.CortaLiveStudio.enter();
 await byButton(els.studioProjects,'Descartável').onclick();
 const studio=els.studioWork;
 await byButton(studio,'Enquadrar cena').onclick();
 const panel=studio.querySelector('.studio-free-frame-panel'),surface=els.studioScreen.querySelector('.studio-free-frame-surface');
 assert.ok(!panel.hidden&&surface);
 const ev=(id,x,y)=>({pointerId:id,button:0,clientX:x,clientY:y,preventDefault(){}});
 surface.listeners.pointerdown(ev(1,60,60));surface.listeners.pointerdown(ev(2,140,140));
 surface.listeners.pointermove(ev(2,170,170));surface.listeners.pointerup(ev(2,170,170));surface.listeners.pointerup(ev(1,60,60));
 const zoom=panel.querySelector('input');assert.ok(Number(zoom.value)>100,'pinch zoom');
 const old=Number(zoom.value);
 surface.listeners.pointerdown(ev(1,100,100));surface.listeners.pointermove(ev(1,130,100));surface.listeners.pointerup(ev(1,130,100));
 assert.equal(writes.length,0,'gestos não alteram originais');
 await byButton(panel,'Aplicar enquadramento').onclick();
 assert.equal(Math.round(writes.at(-1).timeline[0].frameCrop.zoom*100),old);
 assert.ok(writes.at(-1).timeline[0].frameCrop.x<.5);
 assert.equal(writes.at(-1).timeline[1].frameCrop,undefined);
 await els.studioUndo.onclick();assert.equal(writes.at(-1).timeline[0].frameCrop,undefined);
 await byButton(studio,'Enquadrar cena').onclick();await byButton(panel,'Cancelar').onclick();assert.ok(panel.hidden);assert.equal(writes.length,2);
 console.log('PASS pinch, pan, apply to one scene, undo, cancel without saving');
})().catch(e=>{console.error(e);process.exit(1)});
