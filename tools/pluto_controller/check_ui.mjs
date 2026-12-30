// DOM-model state checks; this does not claim rendered-browser coverage.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
const html=fs.readFileSync(new URL('./receiver.html',import.meta.url),'utf8');
const script=html.match(/<script>([\s\S]*?)<\/script>/)[1];
const elements={};
for(const match of html.matchAll(/<[^>]*\bid="([^"]+)"[^>]*>/g)){
 const tag=match[0];elements[match[1]]={value:'',hidden:/\shidden\b/.test(tag),disabled:false,textContent:'',options:[],
  setAttribute(){},add(option){this.options.push(option);if(!this.value)this.value=option.value;},
  replaceChildren(){this.options=[];this.value='';},append(option){this.add(option);}};
}
const context=vm.createContext({document:{getElementById:id=>elements[id]},location:{hash:''},
 sessionStorage:{getItem(){},setItem(){}},history:{replaceState(){}},setTimeout(){},clearTimeout(){},
 Option:class{constructor(text,value){this.textContent=text;this.value=value;this.disabled=false;}}});
vm.runInContext(script.replace(/poll\(\);\s*$/,''),context);
const run=code=>vm.runInContext(code,context);
elements.mode.value='nbfm';
context.sample={connected:true,gain_feature:{version:1},frontend_feature:{version:1,default:'wide',profiles:[
 {id:'wide',label:'Wide',modes:['nbfm','wbfm'],phy_rate_hz:4000000,rate_hz:1000000,bandwidth_hz:1000000,digital_cutoff_hz:500000},
 {id:'voice',label:'Voice',modes:['nbfm'],phy_rate_hz:4000000,rate_hz:500000,bandwidth_hz:200000,digital_cutoff_hz:175000}]},
 backend:{frontend:{requested:'wide',applied:{id:'wide',rate_hz:1000000,bandwidth_hz:1000000}},
 gain:{available:true,applied:{mode:'auto',gain_mdb:71000},limits:{min_mdb:-3000,max_mdb:71000,step_mdb:1000}}}};
assert.equal(elements.gainPanel.hidden,true);assert.equal(elements.frontendPanel.hidden,true);
run('renderGain(sample,true);renderFrontend(sample,true)');
assert.equal(elements.gainPanel.hidden,false);assert.equal(elements.frontendPanel.hidden,false);
assert.equal(elements.frontend.options.length,2);
elements.frontend.value='voice';run('frontendDirty=true;renderFrontend(sample,true)');
assert.equal(elements.frontend.value,'voice');assert.match(elements.frontendState.textContent,/not applied/);
elements.mode.value='wbfm';run('renderFrontend(sample,true)');
assert.equal(elements.frontend.options[1].disabled,true);assert.equal(elements.frontend.value,'wide');
run('renderGain(sample,false);renderFrontend(sample,false)');assert.equal(elements.gainPanel.hidden,true);assert.equal(elements.frontendPanel.hidden,true);
run('renderGain(sample,true);renderFrontend(sample,true)');assert.equal(elements.gainPanel.hidden,false);assert.equal(elements.frontendPanel.hidden,false);
context.sample.file_input=true;run('renderGain(sample,true);renderFrontend(sample,true)');assert.equal(elements.gainPanel.hidden,true);assert.equal(elements.frontendPanel.hidden,true);
console.log('Gain/frontend visibility, mode compatibility, dirty edits and file-input hiding passed (DOM model).');
