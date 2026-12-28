const fs = require('fs'), vm = require('vm'), assert = require('assert');
const html = fs.readFileSync('ems_gpt_core/webui.html','utf8');
const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m=>m[1]);
for (const script of scripts) new vm.Script(script);
// The old regex extracted only the IIFE, hiding the ASI bug at the preceding
// setInterval call. Run the entire script tag exactly as shipped in the page.
const publicationScript=scripts.find(s=>s.includes('function renderPublicationEvidence('));
assert(publicationScript);
const snippet=publicationScript.slice(publicationScript.indexOf('function renderPublicationEvidence('),publicationScript.indexOf('async function loadView('));
const evidenceElements=new Map();
const evidenceContext={document:{getElementById(id){assert(html.includes("id='"+id+"'"));if(!evidenceElements.has(id))evidenceElements.set(id,{});return evidenceElements.get(id);}}};
vm.runInNewContext(snippet,evidenceContext);
evidenceContext.renderPublicationEvidence([]);
assert.equal(evidenceElements.get('publicationEvidenceState').textContent,'Brak opublikowanego śladu');
evidenceContext.renderPublicationEvidence([{status:'REJECTED'},{status:'PUBLISHED',
 publication_evidence:{status:'LINKED',optimizer_sequence:3,optimizer_stage:'PRIMARY_BUY',published_slots:2},
 runtime_provenance:{status:'AVAILABLE',app_version:'0.41.8',backend:'cython_v2',python_source_sha256:'a'.repeat(64),solver_artifact_sha256:'b'.repeat(64),native_kernel_sha256:'c'.repeat(64)},
 published_flow_rows:{status:'AVAILABLE',rows:[{},{}]}}]);
assert(evidenceElements.get('publicationEvidenceState').textContent.includes('niezależny audyt HP'));
assert.equal(evidenceElements.get('publicationRuntime').textContent,'0.41.8 / Cython V2');
assert.equal(evidenceElements.get('publicationSelection').textContent,'#3 · PRIMARY_BUY');
assert.equal(evidenceElements.get('publicationRows').textContent,'2 / 2 · odczytane');
evidenceContext.renderPublicationEvidence([{status:'PUBLISHED'}]);
assert(evidenceElements.get('publicationEvidenceState').textContent.includes('Starszy'));
assert.equal(evidenceElements.get('publicationRuntime').textContent,'—');
const monitors = scripts.filter(s=>s.includes('function initPerformance()'));
assert.equal(monitors.length,1);
const src = monitors[0];
assert(!src.includes('function tick()'), 'Monitor must have an independent script tag');
assert(html.includes("id='performancePanel'"));
const elements = new Map(), intervals = [], requests = [];
const ctx = new Proxy({}, {get:(target,key)=>target[key]||(target[key]=()=>{})});
const element=id=>{
  if(!elements.has(id)){
    assert(html.includes("id='"+id+"'"), 'Missing DOM element: '+id);
    const listeners={};
    elements.set(id,{textContent:'',className:'',value:'1',clientWidth:320,clientHeight:175,
      getContext:()=>ctx,setAttribute(){},addEventListener(k,fn){listeners[k]=fn;},listeners,
      closest:()=>({addEventListener(){}})});
  }
  return elements.get(id);
};
const payload={backend:{name:'cython_v2',reason:'NATIVE_VALIDATED'},from:100,to:150,
  monitor_started_at:100,sample_interval_s:5,bucket_seconds:15,sample_count:2,
  latest:{timestamp:150,cpu_pct:110,rss_mib:60,system_cpu_pct:40,system_ram_pct:50},
  last_plan:{duration_s:.543,status:'PUBLISHED',finished_at:150},
  points:[{timestamp:130,cpu_pct:null,rss_mib:50},{timestamp:150,cpu_pct:150,rss_mib:60}]};
let fail=false, response=payload;
const context={
  document:{getElementById:element,visibilityState:'visible'},
  window:{devicePixelRatio:1,addEventListener(){},fetch:async(url,options)=>{
    requests.push(url);
    assert.equal(options.cache,'no-store');
    return {ok:!fail,status:503,json:async()=>response};
  }},
  setInterval:fn=>{intervals.push(fn);return intervals.length;},console
};
const settle=()=>new Promise(setImmediate);
(async()=>{
  vm.runInNewContext(src,context);await settle();
  assert.deepEqual(requests,['api/performance?hours=1']);
  assert.equal(element('perfBackend').textContent,'Cython V2');
  assert.equal(element('perfCpu').textContent,'110 %');
  assert.equal(element('perfRam').textContent,'60 MiB');
  assert.equal(element('perfSystem').textContent,'40 % / 50 %');
  assert.equal(element('perfPlan').textContent,'0,543 s');
  assert(element('perfStatus').className.includes('ok'));
  assert.equal(intervals.length,1);
  fail=true;await intervals[0]();await settle();
  assert(element('perfStatus').className.includes('no'));
  assert(element('perfStatus').textContent.includes('HTTP 503'));
  assert(element('perfStatus').textContent.includes('dane historyczne'));
  fail=false;response={...payload,backend:{name:'python',reason:'FORCED_PYTHON'},
    latest:{timestamp:100,cpu_pct:null,rss_mib:0,system_cpu_pct:null,system_ram_pct:null},
    last_plan:null,points:[]};
  element('perfRange').value='48';await element('perfRange').listeners.change();await settle();
  assert.equal(requests.at(-1),'api/performance?hours=48');
  assert.equal(element('perfBackend').textContent,'Python');
  assert.equal(element('perfCpu').textContent,'—');
  assert.equal(element('perfRam').textContent,'0 MiB');
  assert.equal(element('perfPlan').textContent,'—');
  assert(element('perfStatus').className.includes('warn'));
  response={...payload,backend:{name:'cython_v1',reason:'FALLBACK_cython_v2=NATIVE_ABI_MISMATCH'}};
  await intervals[0]();await settle();
  assert.equal(element('perfBackend').textContent,'Cython V1');
  assert(element('perfBackend').className.includes('warn'));
  assert(element('perfReason').textContent.includes('NATIVE_ABI_MISMATCH'));
  response={...payload,backend:{name:'cython',reason:'NATIVE_VALIDATED'}};
  await intervals[0]();await settle();
  assert.equal(element('perfBackend').textContent,'Cython V1');
  response=payload;await intervals[0]();await settle();
  assert(element('perfStatus').className.includes('ok'));
  console.log('Performance WebUI: isolated startup, actual engine, CPU/RAM, duration, HTTP error, range, null, stale, recovery OK');
})().catch(error=>{console.error(error);process.exitCode=1;});