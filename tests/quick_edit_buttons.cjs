const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('web/app.js','utf8');
const block=source.slice(source.indexOf('const EDIT_LAYOUTS='),source.indexOf('function formatVideoTime'));
class Element{
 constructor(tag,text='',cls=''){this.tagName=tag;this.textContent=text||'';this.className=cls;this.children=[];this.events={};this.value='';this.dataset={};}
 append(...q){this.children.push(...q);}
 replaceChildren(...q){this.children=q;}
 addEventListener(name,cb){this.events[name]=cb;}
 setAttribute(k,v){this[k]=v;}
 getAttribute(k){return this[k];}
 querySelectorAll(tag){return this.children.flatMap(x=>x instanceof Element?[...(x.tagName===tag?[x]:[]),...x.querySelectorAll(tag)]:[]);}
 pause(){} removeAttribute(k){delete this[k];} load(){}
 get options(){return this.children;}
}
const ids={};const by=id=>ids[id]??(ids[id]=new Element(id));
let state,posted,trace,panel,close;
const api=async(path,method,body)=>{
 const endpoint=path.split('/').at(-1);trace.push([endpoint,method||'GET']);
 if(endpoint==='tools')return JSON.parse(JSON.stringify(state));
 if(endpoint==='edit'&&method==='POST'){posted.push(body);state.edits=[{mode:body.mode,id:'x',state:'pending'}];return {id:'x'};}
 throw Error('Unexpected action: '+endpoint);
};
const st={currentClip:{id:'c'.repeat(32)}};
const env={st,by,api,vm,window:{},document:{querySelectorAll:()=>[]},console,notify:e=>{throw Error(e);},
 el:(t,v,c)=>new Element(t,v,c),actionButton:(icon,t,c,cb)=>Object.assign(new Element('button',t,c),{onclick:cb}),
 appDialog:({title,build})=>new Promise(resolve=>{panel=new Element('body',title);close=resolve;build(panel);}),
 setInterval:()=>123,clearInterval:()=>{}};
vm.runInNewContext(block,env);
const tick=()=>new Promise(r=>setImmediate(r));
const btn=label=>panel.querySelectorAll('button').find(b=>b.textContent===label);
const reset=(more={})=>{trace=[];posted=[];state={feedback:{moment:0,layout:''},original_available:true,edits:[],...more};};
(async()=>{
 reset({edit_extensions:['extend_10','extend_20']});
 by('clipFixEnd').events.click();await tick();
 assert.equal(panel.textContent,'Cortou antes da hora?');
 assert.equal(posted.length,0);
 await btn('Gerar versão com final maior').onclick();
 assert.equal(posted.length,1);assert.equal(posted[0].mode,'extend_10');
 await btn('Gerar versão com final maior').onclick();assert.equal(posted.length,1);
 assert(!trace.some(([e])=>e==='feedback'||e==='publish'));close();await tick();
 reset();
 by('clipFixFrame').events.click();await tick();
 assert.equal(btn('Gerar versão com final maior').disabled,true);
 assert.equal(btn('Gerar versão reenquadrada').disabled,false);
 await btn('Gerar versão reenquadrada').onclick();
 assert.equal(posted[0].mode,'content');
 close();await tick();
 reset({original_available:false,edit_extensions:[]});
 by('clipPlayerTools').events.click();await tick();
 assert(btn('Gerar versão com final maior').disabled);assert(btn('Gerar versão reenquadrada').disabled);
 close();
 console.log('Player shortcuts, explicit alternate edits, legacy compatibility, pending protection and no posting passed.');
})().catch(e=>{console.error(e);process.exitCode=1;});
