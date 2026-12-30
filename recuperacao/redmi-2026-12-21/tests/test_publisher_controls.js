const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const dir=process.argv[2]||__dirname, html=fs.readFileSync(path.join(dir,'index.html'),'utf8'), js=fs.readFileSync(path.join(dir,'app.js'),'utf8'), css=fs.readFileSync(path.join(dir,'style.css'),'utf8');
assert.match(html,/<div[^>]+id="publisherControl"[^>]*>[\s\S]*?id="publisherPause"/,'Pause must stay accessible above scrolling list');
assert.match(css,/#publisherControl\s*\{[^}]*position:sticky/);
assert.match(html,/id="publisherQuality"/);
assert.match(html,/value="quality_uncertain"/);
assert.match(html,/value="quality_low"/);
const ctx=vm.createContext({});
const bloc=js.slice(js.indexOf('function pubPending('),js.indexOf('async function pubThumbnail('));
vm.runInContext(bloc,ctx);
const rows=[
 {state:'REVIEW',editorial_state:'PENDING',publication_score:null,audio_ready:true,score:99},
 {state:'REVIEW',editorial_state:'UNCERTAIN',publication_score:30,audio_ready:true},
 {state:'READY',editorial_state:'REVIEWED',publication_score:85,audio_ready:true},
 {state:'READY',editorial_state:'REVIEWED',publication_score:92,publication_eligible:true,audio_ready:true},
 {state:'QUEUED',editorial_state:'REVIEWED',publication_score:93,publication_eligible:true,audio_ready:true}];
assert.equal(ctx.pubQualityState(rows[0]),'pending');assert.equal(ctx.pubQualityState(rows[1]),'uncertain');assert.equal(ctx.pubQualityState(rows[2]),'low');assert.equal(ctx.pubQualityState(rows[3]),'eligible');
assert.deepEqual(JSON.parse(JSON.stringify(ctx.pubQualityCounts(rows))),{pending:1,uncertain:1,low:1,eligible:1});
assert.equal(ctx.pubCanSchedule(rows[0]),false);assert.equal(ctx.pubCanSchedule(rows[1]),false);assert.equal(ctx.pubCanSchedule(rows[2]),false);assert.equal(ctx.pubCanSchedule(rows[3]),true);
assert.equal(ctx.pubFilterRows(rows,'quality_uncertain','').length,1);
assert.equal(ctx.pubFilterRows(rows,'quality_low','').length,1);
assert.equal(ctx.pubFilterRows(rows,'analysis','').length,1);
assert.match(ctx.pubQualityLabel(rows[1]),/incerta/i);assert.match(ctx.pubQualityLabel(rows[0]),/Aguardando/);
console.log('PASS: persistent control, pending/uncertain/low/eligible, strict approval gate');
const handler=js.slice(js.indexOf("by('publisherPause').addEventListener('click',"),js.indexOf('setInterval(()=>{if(st.authed',js.indexOf("by('publisherPause').addEventListener('click',")));
const fn=js.slice(js.indexOf('function pubSetPauseState('),js.indexOf('async function loadPublisher('));
const control={dataset:{},addEventListener(event,callback){this.click=callback}},notice={},calls=[],messages=[];
const pauseCtx=vm.createContext({by:id=>id==='publisherPause'?control:notice,actionLabel:(button,icon,label)=>{button.label=label},appConfirm:async()=>true,pubApi:async(path,method,body)=>{calls.push({path,method,...body});return {paused:body.paused}},notify:message=>messages.push(message),loadPublisher:async()=>{},pubPaused:false,pubPauseBusy:false,pubPauseEpoch:0});
vm.runInContext(fn+'\n'+handler,pauseCtx);
(async()=>{
 await control.click();assert.equal(pauseCtx.pubPaused,true);assert.equal(control.label,'Retomar envios');assert.match(notice.textContent,/pausados/);assert.equal(control.disabled,false);
 await control.click();assert.equal(pauseCtx.pubPaused,false);assert.equal(control.label,'Pausar envios');assert.deepEqual(calls.map(c=>c.paused),[true,false]);assert.ok(calls.every(c=>c.path==='/api/publisher/pause'&&c.method==='POST'));
 pauseCtx.appConfirm=async()=>false;await control.click();await control.click();assert.equal(calls.length,3);assert.equal(pauseCtx.pubPaused,true);
 console.log('PASS: pause/resume UI follows confirmed server state; canceled resume sends nothing');
})().catch(e=>{console.error(e);process.exitCode=1});
