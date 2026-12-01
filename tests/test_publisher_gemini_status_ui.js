'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const js=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');
function el(tag,text,cls){return {tag,textContent:text||'',cls,children:[],append(...nodes){this.children.push(...nodes)},setAttribute(k,v){this[k]=v}}}
const ctx={el};vm.createContext(ctx);vm.runInContext(js.slice(js.indexOf('const PUB_STATES='),js.indexOf('let pubLoading=')),ctx);
const row={analysis_state:'DEFERRED',analysis_phase:'DEFERRED',analysis_percent:0,audio_ready:false,gemini_review_required:true,gemini_analysis:{state:'DONE',result:{titles:['Example']}}};
let p=ctx.pubProgress(row);assert.equal(p.children[1].value,100);assert.equal(p.children[1]['aria-label'],'Progresso Gemini');assert.match(p.children[0].children[0].textContent,/revisão necessária/);assert.match(p.children[3].textContent,/recursos disponíveis/);assert.match(ctx.pubAnalysisLabel(row),/revisão complementar/);
p=ctx.pubProgress({...row,gemini_review_required:false,gemini_analysis:null});assert.equal(p.children[1].value,0);assert.match(p.children[0].children[0].textContent,/recursos disponíveis/);
p=ctx.pubProgress({...row,audio_ready:true,gemini_ready:true,analysis_percent:100});assert.equal(p.children[1].value,100);assert.match(p.children[0].children[0].textContent,/pronta/);console.log('PUBLISHER_GEMINI_STATUS_UI_OK');
