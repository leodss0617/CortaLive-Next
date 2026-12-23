const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const r=process.argv[2],app=fs.readFileSync(path.join(r,'web/app.js'),'utf8'),css=fs.readFileSync(path.join(r,'web/style.css'),'utf8');
const fn=app.match(/function kickChatHeight\(bottom,videoBottom,headerHeight\)\{[^}]+\}/);
assert(fn,'Falta altura dinâmica do chat');
const height=vm.runInNewContext(fn[0]+';kickChatHeight');
assert.equal(height(650,225,44),373);
assert.equal(height(800,230,44),518);
assert.equal(height(200,190,44),112);
assert(app.includes("focusCard(w<700&&h>350&&player?card:null)"));
assert(app.includes("window.scrollTo({top:0,behavior:'instant'})"));
assert(css.includes('height:var(--kick-chat-height,44svh)'));
assert(css.includes('body.kick-chat-focus #tab-live>:not(#livegrid)'));
console.log('7 verificações: foco no player, altura dinâmica do chat, mínimo e layout.');

