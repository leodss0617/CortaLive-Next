const assert=require('node:assert/strict');
const fs=require('node:fs');const vm=require('node:vm');
const filename=process.argv[2]||'app.js';const code=fs.readFileSync(filename,'utf8');
const start=code.indexOf('function renderPublisherQuality('), end=code.indexOf('async function loadPublisher()',start);
assert(start>=0 && end>start,'The publishing summary must render structured, labelled data instead of a single paragraph');
class E{constructor(tag,text='',cls=''){this.tag=tag;this.text=text;this.cls=cls;this.children=[]}append(...items){this.children.push(...items)}replaceChildren(...items){this.children=items;this.text=''}querySelector(sel){return this.children.find(x=>'.'+x.cls===sel)||null}get textContent(){return this.text+this.children.map(x=>x.textContent).join(' ')}}
const box=new E('p','Consultando avaliações…');const el=(tag,text,cls)=>new E(tag,text??'',cls??'');
const ctx={el,by:(id)=>{assert.equal(id,'publisherQuality');return box}};
vm.createContext(ctx);vm.runInContext(code.slice(start,end),ctx);
let count=0;
for(const min of [0,10,85,100])for(const q of [{pending:0,eligible:0,low:0,uncertain:0},{pending:3,eligible:2,low:8,uncertain:7},{pending:0,eligible:1,low:0,uncertain:0},{pending:5,eligible:0,low:0,uncertain:19},{pending:9,eligible:0,low:34,uncertain:10}]){
 ctx.renderPublisherQuality(q,min,'Análise automática ativa','20:54:29');
 const checked=q.eligible+q.low+q.uncertain;assert.equal(box.children[0].textContent,`${checked} de ${checked+q.pending} avaliados`);
 const cells=box.children[1].children;assert.equal(cells.length,4);const expected=[[q.pending,'Aguardando nota'],[q.eligible,`Acima de ${min}`],[q.low,`Até ${min}`],[q.uncertain,'Avaliações incertas']];
 for(let i=0;i<4;i++){assert.equal(cells[i].children[0].textContent,String(expected[i][0]));assert.equal(cells[i].children[1].textContent,expected[i][1]);}
 assert(box.textContent.includes('Atualizado 20:54:29'));assert(box.textContent.includes('Análise automática ativa'));assert.equal(box.textContent.includes('Nenhum corte liberado ainda.'),q.eligible===0);
 const before=box.textContent;ctx.markPublisherQualityStale();ctx.markPublisherQualityStale();assert(box.textContent.startsWith(before));assert.equal(box.children.filter(x=>x.cls==='publisher-quality-stale').length,1);
 ctx.renderPublisherQuality(q,min,'Análise automática ativa','20:55:00');assert(!box.textContent.includes('Aguardando nova consulta'));count++;
}
console.log(`${count} cenários de nota, contagem, ausência de aprovados, falha e atualização: OK`);
