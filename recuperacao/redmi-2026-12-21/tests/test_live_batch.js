const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const src=fs.readFileSync('web/app.js','utf8');
const snippet=src.slice(src.indexOf('function pubLiveGroups('),src.indexOf('function pubRenderRows()'))+'\n'+src.slice(src.indexOf('async function openPublisherBatch('),src.indexOf('async function openPublisherReview('));
class N{constructor(tag,text){this.tagName=tag;this.textContent=text||'';this.children=[];this.style={};this.classList={remove(){},add(){}};this.listeners={};this.value='';this.checked=false;}
 append(...x){this.children.push(...x);} replaceChildren(...x){this.children=x;} addEventListener(k,f){this.listeners[k]=f;} setAttribute(){} scrollIntoView(){} focus(){}}
function flatten(n){return [n,...n.children.filter(c=>c instanceof N).flatMap(flatten)]}
async function run(){
 const live='hybrid-vps-'+'f'.repeat(32), other='hybrid-vps-'+'e'.repeat(32), ready=i=>({id:i.repeat(32),review_digest:'a'.repeat(64),live_id:live,source_name:'Streamer',caption:'Descrição #Streamer',state:'REVIEW',audio_ready:true,duration:480,context:'conservative'});
 let rows=[ready('a'),ready('b'),{...ready('c'),live_id:other},{...ready('d'),audio_ready:false}];
 const root=new N('root');let sends=[],alerts=[];const opts={account:'demo',username:'teste',can_post:true,noncommercial:true,privacy:['PUBLIC_TO_EVERYONE'],public_only_direct:true,duration_max:600,interactions:{}};
 const ctx={el:(t,x)=>new N(t,x),btn:(t,c,f)=>Object.assign(new N('button',t),{click:f}),by:()=>root,document:{createTextNode:t=>t},pubCanSchedule:r=>r.state==='REVIEW'&&r.audio_ready===true,closePublisherReview:()=>{},pubReviewVersion:1,st:{tab:'publisher'},pubThumbs:new Map(),pubApi:async(url,method,body)=>{if(method==='POST'){sends.push(body);return {queued:body.items.length}}return opts;},notify:t=>alerts.push(t),loadPublisher:async()=>{},console};
 vm.createContext(ctx);vm.runInContext(snippet,ctx);
 assert.equal(typeof ctx.pubLiveGroups,'function');
 const groups=ctx.pubLiveGroups(rows);assert.equal(groups.length,2);assert.equal(groups[0].rows.length,2);assert.equal(groups[1].rows.length,1);
 const p=ctx.openPublisherBatch(live,groups[0].rows);rows.push(ready('e'));await p;
 assert.equal(sends.length,0);let nodes=flatten(root);assert.equal(nodes.filter(n=>n.tagName==='video').length,2);
 const checks=nodes.filter(n=>n.tagName==='input'&&n.type==='checkbox'&&n.checked);assert.equal(checks.length,2);
 checks[1].checked=false;checks[1].listeners.change?.();
 const submit=flatten(root).find(n=>n.tagName==='button'&&n.textContent.startsWith('Autorizar'));assert(submit);
 await submit.click();assert.equal(sends.length,1);assert.equal(sends[0].items.length,1);assert.equal(sends[0].items[0].id,ready('a').id);assert.equal(sends[0].live_id,live);assert.equal(sends[0].consent,true);
 console.log('UI explicit batch approval: preview two, deselect one, new third not authorized');
}
run().catch(e=>{console.error(e);process.exitCode=1});
