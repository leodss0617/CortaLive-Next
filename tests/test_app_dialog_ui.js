'use strict';
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const js=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');
class E{
 constructor(tag,text='',cls=''){this.tagName=tag.toUpperCase();this.textContent=text;this.className=cls;this.children=[];this.attrs={};this.events={};this.inert=false;this.disabled=false;this.isConnected=true;this.classList={add:x=>this.className+=' '+x,remove:x=>this.className=this.className.split(' ').filter(y=>y!==x).join(' ')}}
 append(...nodes){this.children.push(...nodes)}replaceChildren(...nodes){this.children=nodes}
 setAttribute(k,v){this.attrs[k]=v}addEventListener(k,f){this.events[k]=f}focus(){doc.activeElement=this}select(){this.selected=true}
 click(){if(!this.disabled)this.events.click?.({target:this})}
}
const root=new E('div','','hidden'),main=new E('main'),trigger=new E('button');const doc={body:new E('body'),activeElement:trigger};doc.body.append(main,root);
let stack=[{cortaLiveClipPlayer:true}];const history={get state(){return stack.at(-1)},pushState(s){stack.push(s)},back(){stack.pop();ctx.finishAppDialog(null,true)}};
const ctx={document:doc,history,by:()=>root,el:(...a)=>new E(...a),btn:(title,cls,handler)=>{const b=new E('button',title,cls);b.addEventListener('click',handler);return b},actionIcon:n=>new E('svg',n),actionButton:(icon,title,cls,handler)=>{const b=new E('button',title,cls);b.addEventListener('click',handler);return b}};
vm.createContext(ctx);vm.runInContext(js.slice(js.indexOf('let activeAppDialog='),js.indexOf('const studioOpenHelp=')),ctx);
const find=(n,p)=>p(n)?n:n.children.map(c=>find(c,p)).find(Boolean);
const named=(text)=>find(root,n=>n.tagName==='BUTTON'&&n.textContent===text);
(async()=>{
 let pending=ctx.appScore(80);assert.equal(main.inert,true);assert.equal(stack.length,2);
 let field=find(root,n=>n.type==='number'),slider=find(root,n=>n.type==='range');
 assert.equal(field.value,'80');assert.equal(slider.value,'80');
 slider.value='60';slider.events.input();assert.equal(field.value,'60');
 field.value='101';field.events.input();assert.equal(named('Salvar nota').disabled,true);
 field.value='0';field.events.input();assert.equal(named('Salvar nota').disabled,false);
 named('Salvar nota').click();assert.equal(await pending,0);assert.equal(stack.length,1);assert.equal(main.inert,false);
 pending=ctx.appConfirm('Excluir histórico?','Clipes preservados','Excluir histórico',true,'trash');named('Cancelar').click();assert.equal(await pending,false);
 pending=ctx.appConfirm('Excluir histórico?','Clipes preservados','Excluir histórico',true,'trash');named('Excluir histórico').click();assert.equal(await pending,true);
 pending=ctx.appInput('Editar título','Novo título','original');field=find(root,n=>n.tagName==='INPUT');field.value='novo';named('Salvar').click();assert.equal(await pending,'novo');
 pending=ctx.appScore(80);history.back();assert.equal(await pending,null);assert.equal(stack[0].cortaLiveClipPlayer,true);
 pending=ctx.appScore(80);root.onclick({target:root});assert.equal(await pending,null);
 pending=ctx.appScore(80);ctx.appDialogKeydown({key:'Escape',preventDefault(){}});assert.equal(await pending,null);
 pending=ctx.appScore(80);assert.equal(await ctx.appScore(60),null);named('Cancelar').click();assert.equal(await pending,null);
 assert.ok(!/\b(?:alert|confirm|prompt)\s*\(/.test(js));
 console.log('APP_DIALOG_UI_OK');
})().catch(e=>{console.error(e);process.exitCode=1});
