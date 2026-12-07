const assert=require('node:assert/strict');
const {apply,clean,create,day,statusOf}=require('../web/clip-filters.js');
const local=(y,m,d)=>new Date(y,m-1,d,12).getTime()/1000;
const a={id:'a',title:'A reação do Japão',source_name:'Coringa',source_date:local(2026,12,6)};
const b={id:'b',title:'A espera',suggested_title:'Gabe revê a reação',source_name:'Gábê',created:local(2026,12,7),reedited:true};
const c={id:'c',title:'Terminou',series_title:'Japão Parte 2',source_name:'Gabe',source_date:local(2026,12,8),reedited:1,published:true};
const d={id:'d',title:'Sem data',source_name:'Coringa',source_date:Infinity,created:0,publication_state:'DRAFT'};
const clips=[a,b,c,d], ids=list=>list.map(x=>x.id);
assert.equal(clean('  RÉaçÃo \n Japão '),'reacao japao');
assert.equal(day(b),'2026-12-07');
assert.equal(day(d),'');
assert.deepEqual(ids(apply(clips,{query:'JAPAO'})),['a','c']);
assert.deepEqual(ids(apply(clips,{query:'DO reacao'})),['a']);
assert.deepEqual(ids(apply(clips,{from:'2026-12-07',to:'2026-12-08',channel:'gabe'})),['b','c']);
assert.deepEqual(ids(apply(clips,{from:'2026-12-08',to:'2026-12-06'})),[]);
assert.deepEqual(ids(apply(clips,{status:'ready'})),['a','d']);
assert.deepEqual(ids(apply(clips,{status:'reedited'})),['b','c']);
assert.deepEqual(ids(apply(clips,{status:'published'})),['c']);
assert.equal(statusOf({publication_state:'PUBLISHED'}).published,true);
assert.strictEqual(apply(clips,{query:'REACAO'})[0],a);

class Element{
 constructor(tag){this.tagName=tag;this.children=[];this.events={};this.dataset={};this.classList={add(){}};}
 append(...values){this.children.push(...values);}
 replaceChildren(...values){this.children=values;}
 get options(){return this.children;}
 addEventListener(k,fn){this.events[k]=fn;}
 setAttribute(k,v){this[k]=v;}
 focus(){this.focused=true;}
}
(async()=>{
 const widget=create(), container=new Element('div');container.ownerDocument={createElement:t=>new Element(t)};
 let changes=0;widget.mount(container,()=>changes++);widget.sync(clips);
 const fields=container.children[0].children;
 const [query,channel,from,to,status]=fields.slice(0,5).map(label=>label.children[1]);
 const reset=fields[5];
 assert.deepEqual(channel.options.map(o=>o.value),['','coringa','gabe']);
 assert.equal(widget.active(),false);assert.equal(reset.disabled,true);
 query.value='Japão';query.events.input();channel.value='gabe';channel.events.change();
 assert.equal(changes,1);assert.deepEqual(ids(widget.filter(clips)),['c']);
 assert.equal(reset.disabled,false);const signature=widget.signature();
 widget.sync([a]); assert.equal(channel.value,'gabe');assert.equal(channel.options.at(-1).textContent,'Gábê');
 assert.equal(widget.signature(),signature);
 await new Promise(r=>setTimeout(r,140));assert.equal(changes,1);
 status.value='published';status.events.change();assert.deepEqual(ids(widget.filter(clips)),['c']);
 from.value='2026-12-08';from.events.change();
 to.value='2026-12-01';to.events.change();assert.equal(from['aria-invalid'],'true');
 assert.match(container.children[1].textContent,/data inicial/);
 reset.events.click();assert.equal(widget.active(),false);assert.equal(query.focused,true);
 assert.equal(from['aria-invalid'],'false');assert.deepEqual(ids(widget.filter(clips)),['a','b','c','d']);
 console.log('Título sem acento, streamer, data inclusiva, status, filtro combinado, sincronização e limpeza passaram.');
})().catch(err=>{console.error(err);process.exitCode=1;});
