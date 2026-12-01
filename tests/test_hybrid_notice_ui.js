'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
class Element {
 constructor(tag,text,cls=''){this.tag=tag;this.textContent=text||'';this.cls=cls;this.children=[];this.dataset={};this.open=false;this.classes=new Set();this.classList={add:x=>this.classes.add(x),remove:x=>this.classes.delete(x)};}
 append(...nodes){this.children.push(...nodes)}
 replaceChildren(...nodes){this.children=nodes}
 querySelector(selector){const c=selector.slice(1);for(const child of this.children){if(child.cls.split(' ').includes(c))return child;const nested=child.querySelector(selector);if(nested)return nested}return null}
 setAttribute(k,v){this[k]=v} removeAttribute(k){if(k==='open')this.open=false;else delete this[k]}
}
const root=new Element('div'), window={CortaLiveAndroid:{backendName:()=> 'Híbrido Termux + VPS'}};
const calls=[];const ctx={window,by:()=>root,el:(...a)=>new Element(...a),btn:(label,cls,handler)=>Object.assign(new Element('button',label,cls),{handler}),api:async(...args)=>{calls.push(args);return {retried:0}},notify:()=>{},refresh:async()=>{}};
const js=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');
vm.createContext(ctx);vm.runInContext(js.slice(js.indexOf('function renderHybridNotice('),js.indexOf('function update(data)')),ctx);
const data={hybrid:{enabled:true,media_consent:true,sync:{pending_analysis:0,pending_deletions:0,failed:3,recent:[{state:'FAILED',action:'ANALYZE',stage:'error',attempts:1,last_error:'FINAL_CLIP_UNAVAILABLE',clip_id:'old'}]}}};
ctx.renderHybridNotice(data);
const panel=root.querySelector('.hybrid-details');assert.equal(panel.tag,'details');assert.equal(panel.open,false);assert.equal(panel.querySelector('.hybrid-summary-label').textContent,'Modo híbrido ativo');assert.equal(panel.querySelector('.hybrid-question').textContent,'?');
let body=panel.querySelector('.hybrid-detail-body');assert.ok(body.children.some(e=>e.textContent.includes('3 falha(s)')));assert.ok(body.children.some(e=>e.textContent.includes('FINAL_CLIP_UNAVAILABLE')));assert.equal(body.children.filter(e=>e.tag==='button').length,0);
panel.open=true;ctx.renderHybridNotice(data);assert.equal(panel.open,true);assert.equal(root.querySelector('.hybrid-details'),panel);
data.hybrid.sync.recent=[{state:'FAILED',action:'ANALYZE',stage:'error',last_error:'REMOTE_UNAVAILABLE',clip_id:'retry-me'}];ctx.renderHybridNotice(data);assert.equal(panel.open,true);const retry=body.children.find(e=>e.tag==='button');assert.ok(retry);
(async()=>{await retry.handler();assert.equal(calls[0][0],'/api/hybrid/retry-analysis');assert.equal(calls[0][2].clip_id,'retry-me');assert.equal(retry.disabled,false);window.CortaLiveAndroid.backendName=()=> 'Termux';ctx.renderHybridNotice(data);assert.equal(root.classes.has('hidden'),true);assert.equal(panel.open,false);window.CortaLiveAndroid.backendName=()=> 'Híbrido Termux + VPS';ctx.renderHybridNotice(data);assert.equal(root.classes.has('hidden'),false);assert.equal(panel.open,false);console.log('HYBRID_NOTICE_UI_OK')})().catch(e=>{console.error(e);process.exitCode=1});
