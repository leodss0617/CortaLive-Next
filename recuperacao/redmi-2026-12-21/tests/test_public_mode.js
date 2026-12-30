const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const src=fs.readFileSync('web/app.js','utf8');
const review=src.slice(src.indexOf('async function openPublisherReview(row)'),src.indexOf("by('publisherFilter').addEventListener"));
class N{
 constructor(tag,text){this.tagName=tag;this.textContent=text||'';this.children=[];this.style={};this.classList={remove(){},add(){}};this.listeners={};this.value='';this.checked=false;}
 append(...x){this.children.push(...x);if(this.tagName==='select'&&this.children.length===x.length)this.value=x[0].value;}
 replaceChildren(...x){this.children=x;}
 addEventListener(k,f){this.listeners[k]=f;}
 scrollIntoView(){}
 focus(){}
}
function flatten(n){return [n,...n.children.filter(c=>c instanceof N).flatMap(flatten)]}
async function scenario(opts,mode='direct'){
 const root=new N('root');let sends=[],alerts=[];
 const context={el:(tag,text)=>new N(tag,text),btn:(t,c,f)=>Object.assign(new N('button',t),{click:f}),by:()=>root,document:{createTextNode:t=>t},pubCanSchedule:()=>true,closePublisherReview:()=>{},pubReviewVersion:1,st:{tab:'publisher'},pubThumbs:new Map([['abc','thumb']]),pubApi:async(url,method,body)=>{if(method==='POST'){sends.push(body);return {state:'QUEUED'}}return opts;},pubCopyCaption:()=>{},studioHelp:(t,v)=>new N('p',t),notify:(t)=>alerts.push(t),loadPublisher:async()=>{},console};
 vm.createContext(context);vm.runInContext(review,context);await context.openPublisherReview({id:'abc',duration:10,caption:'Teste #Clipes',context:'title'});
 let nodes=flatten(root);const selects=nodes.filter(n=>n.tagName==='select');assert.equal(selects.length,2);
 const visibility=selects[1];
 if(mode==='draft'){selects[0].value='draft';selects[0].listeners.change();}
 const submit=flatten(root).find(n=>n.tagName==='button'&&n.textContent.startsWith('Autorizar'));
 assert(submit);assert.equal(sends.length,0);
 const eligible=opts.public_only_direct===true&&opts.privacy.length===1&&opts.privacy[0]==='PUBLIC_TO_EVERYONE'&&mode==='direct';
 if(eligible){assert.match(submit.textContent,/Público/);await submit.click();assert.equal(sends.length,1);assert.equal(sends[0].privacy,'PUBLIC_TO_EVERYONE');assert.equal(sends[0].consent,true);assert.equal(sends[0].reviewed,true);}
 else {await submit.click();assert.equal(sends.length,0);assert.match(alerts.at(-1),/visibilidade/);}
}
(async()=>{const opts={account:'demo',username:'teste',can_post:true,noncommercial:true,privacy:['PUBLIC_TO_EVERYONE'],public_only_direct:true,duration_max:600,interactions:{}};await scenario(opts);await scenario({...opts,public_only_direct:false});await scenario({...opts,privacy:['PUBLIC_TO_EVERYONE','SELF_ONLY']});await scenario(opts,'draft');console.log('4 UI scenarios passed: explicit public click, fallback, multiple levels, draft');})().catch(e=>{console.error(e);process.exitCode=1});
