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
context.sample.file_input=false;elements.mode.value='nbfm';
context.sample.frontend_controls={version:1,restart_required:true,options:[
 {modes:['nbfm'],phy_rate_hz:4000000,rate_hz:1000000,bandwidths_hz:[200000,350000,1000000],digital_cutoffs_hz:[250000,375000,500000]},
 {modes:['nbfm'],phy_rate_hz:4000000,rate_hz:500000,bandwidths_hz:[200000,350000,1000000],digital_cutoffs_hz:[125000,175000]},
 {modes:['wbfm'],phy_rate_hz:4000000,rate_hz:1000000,bandwidths_hz:[800000,1000000],digital_cutoffs_hz:[500000]}]};
context.sample.checked_target={radio:'',host:'',backend:'',identity_file:''};
run('lastState=sample;renderFrontend(sample,true)');assert.equal(elements.frontendAdvanced.hidden,false);
elements.frontendBandwidth.value='350000';elements.frontendBandwidth.onchange();
assert.equal(elements.frontend.value,'custom');assert.equal(run('readFrontend().bandwidth_hz'),350000);
elements.frontendRate.value='500000';elements.frontendRate.onchange();
assert.equal(run('readFrontend().rate_hz'),500000);assert.equal(run('readFrontend().bandwidth_hz'),350000);
assert.equal(run('readFrontend().digital_cutoff_hz'),125000);
elements.frontendCutoff.value='175000';elements.frontendCutoff.onchange();run('renderFrontend(sample,true)');
assert.equal(run('readFrontend().digital_cutoff_hz'),175000);
const rateOption=elements.frontendRate.options[0];run('renderFrontend(sample,true)');assert.equal(elements.frontendRate.options[0],rateOption,'Polling must not rebuild unchanged options');
elements.mode.value='wbfm';run('renderFrontend(sample,true)');
assert.equal(run('readFrontend().rate_hz'),1000000);assert.equal(run('readFrontend().bandwidth_hz'),800000);assert.equal(run('readFrontend().digital_cutoff_hz'),500000);
elements.mode.value='nbfm';elements.frontend.value='voice';elements.frontend.onchange();
assert.equal(elements.frontendRate.value,'500000');assert.equal(elements.frontendCutoff.value,'175000');
elements.frontend.value='custom';elements.frontend.onchange();assert.equal(run('readFrontend().digital_cutoff_hz'),175000);
context.sample.frontend_controls=null;run('renderFrontend(sample,true)');assert.equal(elements.frontendAdvanced.hidden,true);assert.equal(elements.frontend.options.length,2);
context.sample.hardware_rate_feature={version:1,default_hz:4000000,rates_hz:[3000000,4000000]};
context.sample.frontend_controls={version:1,restart_required:true,options:[
 {modes:['nbfm'],phy_rate_hz:4000000,rate_hz:1000000,bandwidths_hz:[200000,350000,1000000],digital_cutoffs_hz:[250000,375000,500000]},
 {modes:['nbfm'],phy_rate_hz:4000000,rate_hz:500000,bandwidths_hz:[200000,350000,1000000],digital_cutoffs_hz:[125000,175000]},
 {modes:['wbfm'],phy_rate_hz:4000000,rate_hz:1000000,bandwidths_hz:[800000,1000000],digital_cutoffs_hz:[500000]}]};
elements.mode.value='nbfm';run('renderFrontend(sample,true)');assert.equal(elements.hardwareRateLabel.hidden,false);
elements.frontendHardware.value='3000000';elements.frontendHardware.onchange();assert.equal(run('readFrontend().phy_rate_hz'),3000000);
elements.frontendRate.value='500000';elements.frontendRate.onchange();assert.equal(run('readFrontend().phy_rate_hz'),3000000);
elements.mode.value='wbfm';run('renderFrontend(sample,true)');assert.equal(run('readFrontend().phy_rate_hz'),3000000);assert.equal(run('readFrontend().rate_hz'),1000000);
elements.frontend.value='wide';elements.frontend.onchange();assert.equal(elements.frontendHardware.value,'4000000');
context.sample.hardware_rate_feature=null;run('renderFrontend(sample,true)');assert.equal(elements.hardwareRateLabel.hidden,true);
context.sample.backend.capabilities={clock_chain:{version:1}};context.sample.backend_age_ms=100;context.sample.backend.rate_hz=500000;context.sample.backend.software_decimation=6;
context.sample.backend.clocks={kind:'ad9361_driver',rx_hz:[1152000000,36000000,12000000,6000000,3000000,3000000],tx_hz:[1152000000,36000000,12000000,6000000,3000000,3000000],capture_hz:3000000,rx_fir:false,tx_fir:false};
run('renderClocks(sample)');assert.match(elements.clockRx.textContent,/ADC 36 MS\/s/);assert.match(elements.clockOutput.textContent,/DSP 0.5 MS\/s/);assert.match(elements.clockTx.textContent,/RX FIR bypassed/);
context.sample.backend.clocks={kind:'at86rf215_fixed_sdk',rx_hz:[32000000,4000000,500000],tx_hz:[],capture_hz:500000,rx_fir:null,tx_fir:null};
run('renderClocks(sample)');assert.match(elements.clockTx.textContent,/device architecture/);
context.sample.backend_age_ms=3000;run('renderClocks(sample)');assert.equal(elements.clockOutput.textContent,'');context.sample.backend_age_ms=100;
context.sample.rssi_feature={version:1,unit:'dB',reference:'relative',calibrated:false,decimal_places:2};
context.sample.backend_age_ms=100;context.sample.backend.rssi={value:123.25};
run('renderRssi(sample)');assert.equal(elements.rssiMetric.hidden,false);assert.equal(elements.rssiValue.textContent,'123.25 dB');assert.match(elements.rssiNote.textContent,/Relative/);
context.sample.rssi_feature={version:1,unit:'dBm',reference:'nominal_input',calibrated:false,decimal_places:0};context.sample.backend.rssi.value=-75;
run('renderRssi(sample)');assert.equal(elements.rssiValue.textContent,'-75 dBm');assert.match(elements.rssiNote.textContent,/Nominal/);
for(const bad of [null,undefined,'-75',false,NaN,Infinity,-1001]){context.sample.backend.rssi.value=bad;run('renderRssi(sample)');assert.equal(elements.rssiValue.textContent,'—');assert.equal(elements.rssiNote.textContent,'Unavailable');}
context.sample.backend.rssi.value=0;run('renderRssi(sample)');assert.equal(elements.rssiValue.textContent,'0 dBm');
context.sample.backend_age_ms=2501;run('renderRssi(sample)');assert.equal(elements.rssiValue.textContent,'—');assert.match(elements.rssiNote.textContent,/stale/);
context.sample.backend_age_ms=100;run('renderRssi(sample)');assert.equal(elements.rssiValue.textContent,'0 dBm');
context.sample.busy=true;run('renderRssi(sample)');assert.equal(elements.rssiValue.textContent,'—');context.sample.busy=false;
context.sample.connected=false;run('renderRssi(sample)');assert.equal(elements.rssiValue.textContent,'—');assert.equal(elements.rssiNote.textContent,'Start reception');
context.sample.connected=true;context.sample.file_input=true;run('renderRssi(sample)');assert.equal(elements.rssiMetric.hidden,true);
context.sample.file_input=false;context.sample.rssi_feature=null;run('renderRssi(sample)');assert.equal(elements.rssiMetric.hidden,true);
context.sample.rssi_feature={version:1,unit:'dB',reference:'relative',calibrated:false,decimal_places:2};context.sample.backend.rssi.value=123;
run('renderRssi(sample)');await run('poll()');assert.equal(elements.rssiValue.textContent,'—');assert.equal(elements.rssiNote.textContent,'UI disconnected');
console.log('Frontend/gain and numeric RSSI units, zero/null/invalid values, stale/busy/idle/file/legacy states and disconnect clearing passed (DOM model).');
