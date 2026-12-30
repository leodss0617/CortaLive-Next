const assert=require('assert/strict'),vm=require('vm'),s=require('fs').readFileSync('web/app.js','utf8');const ctx={};vm.createContext(ctx);vm.runInContext(s.slice(s.indexOf('function pubPending('),s.indexOf('async function pubThumbnail('))+s.slice(s.indexOf('function pubLiveGroups('),s.indexOf('function pubRenderRows(')),ctx);
const row=(id,score,eligible=true)=>({id,score,publication_eligible:eligible,state:'REVIEW',audio_ready:true,live_id:'live01',review_digest:'a'.repeat(64),source_name:'Gabepeixe'});
let r=[row('one',85),row('two',85.1),row('three',99,false),row('four',84.9),row('five',96)];
assert.deepEqual(Array.from(ctx.pubFilterRows(r,'review',''),x=>x.id),['two','five']);assert.equal(ctx.pubLiveGroups(r)[0].rows.length,2);
console.log('UI strict cutoff, no approval button below or equal to 85');
