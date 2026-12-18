// Simulated controls: no browser or live Gemini requests required.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const nodes=new Map();
const document={getElementById(id){if(!nodes.has(id))nodes.set(id,{textContent:'',value:'',disabled:false,hidden:false,addEventListener(){},replaceChildren(){},append(){}});return nodes.get(id)}};
const ctx=vm.createContext({document,sessionStorage:{getItem:()=>null,setItem(){},removeItem(){}},fetch:async()=>({ok:true,json:async()=>[]}),setInterval(){},URLSearchParams,console});
vm.runInContext(fs.readFileSync('studio/static/app.js','utf8'),ctx);
const run=s=>vm.runInContext(s,ctx),node=id=>document.getElementById(id);
run("subtitleControls({id:'A',settings:{burn_subtitles:true},job:{state:'failed'}})");
assert.equal(node('subtitle-mode').value,'true');assert.equal(node('subtitle-mode').disabled,false);assert.equal(node('subtitle-save').disabled,true);
node('subtitle-mode').value='false';node('subtitle-mode').onchange();assert.equal(node('subtitle-save').disabled,false);
run("subtitleControls({id:'A',settings:{burn_subtitles:true},job:{state:'failed'}})");assert.equal(node('subtitle-mode').value,'false');assert.equal(node('subtitle-save').disabled,false);
run("subtitleControls({id:'B',settings:{burn_subtitles:true},job:{state:'running'}})");assert.equal(node('subtitle-mode').value,'true');assert.equal(node('subtitle-mode').disabled,true);assert.equal(node('subtitle-save').disabled,true);
run("subtitleControls({id:'C',settings:{burn_subtitles:false},job:{state:'completed'}})");assert.equal(node('subtitle-mode').value,'false');assert.equal(node('subtitle-mode').disabled,false);assert.equal(node('subtitle-save').textContent,'Save & regenerate export');
console.log('PASS: subtitle selection, refresh preservation, project isolation, active-job lock and completed-project action');
