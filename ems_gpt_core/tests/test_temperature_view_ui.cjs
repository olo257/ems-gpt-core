/* Exercise the identical real panel script with synthetic DOM + HTTP fixtures. */
const fs=require("fs"),vm=require("vm"),assert=require("assert");
const path=require("path");
const core=path.resolve(__dirname,"../webui.html");
const hp=path.resolve(__dirname,"../ems_gpt_hp/webui");
const files=fs.existsSync(core)?[[fs.readFileSync(core,"utf8"),null]]:
  [[fs.readFileSync(hp+"/index.html","utf8"),fs.readFileSync(hp+"/app.js","utf8")]];
const scripts=files.map(([html,js])=>{
  const source=js||[...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].find(m=>m[1].includes("function sharedTemperaturePanel"))[1];
  return source.slice(source.indexOf("(function sharedTemperaturePanel(){")).trim();
});
const expected="2026-12-29T22:45:00+00:00",older="2026-12-29T22:00:00+00:00";
function read(value,slot,late=false){return {value_c:value,slot_start_utc:slot,recorded_at_utc:"2026-12-29T23:02:00+00:00",late}}
const baseline={contract:"CORE_TEMPERATURE_VIEW_V1",source:"HA_RECORDER_TIME_WEIGHTED_V1",status:"OK",recovery_status:"NO_GAPS",
  timezone:"Europe/Warsaw",expected_slot_start_utc:expected,expected_quarters:4,
  checked_at_utc:"2026-12-29T23:03:00+00:00",cutover_utc:"2026-12-29T22:00:00+00:00",
  window_start_utc:older,window_end_utc:"2026-12-29T23:00:00+00:00",
  channels:{room:{latest:read(21.3,expected),entity_id:"sensor.room",available:4,expected:4,missing:0,late:0},
  outdoor:{latest:read(0,expected),entity_id:"sensor.outdoor",available:4,expected:4,missing:0,late:0}},
  quarters:[{slot_start_utc:expected,room:read(21.3,expected),outdoor:read(0,expected)}]};
const recovered={...read(21.3,expected),bridged:true,source:"HA_RECORDER_5MIN_BRIDGED_V1"};
const variants=[
  ["bridged",{...baseline,channels:{...baseline.channels,room:{...baseline.channels.room,latest:recovered}},
    quarters:[{slot_start_utc:expected,room:recovered,outdoor:read(0,expected)}]},["21,30 °C","0,00 °C","Wszystkie oczekiwane","Kwadrans",false]],
  ["complete",baseline,["21,30 °C","0,00 °C","Wszystkie oczekiwane", "Kwadrans", false]],
  ["mismatch",{...baseline,status:"GAPS",recovery_status:"GAPS_REMAIN",channels:{...baseline.channels,outdoor:{...baseline.channels.outdoor,latest:read(4.2,older,true),missing:3,available:1,late:1}},quarters:[{slot_start_utc:expected,room:read(21.3,expected),outdoor:null}]},["21,30 °C","4,20 °C","różnych kwadransów","opóźniony",false]],
  ["unavailable",{...baseline,status:"UNAVAILABLE",recovery_status:"UNKNOWN",channels:{},quarters:[]},["—","—","Brak dostępu","Brak potwierdzonego",false]],
  ["legacy",{...baseline,status:"LEGACY",recovery_status:"NOT_APPLICABLE",cutover_utc:null,expected_slot_start_utc:null,expected_quarters:0,channels:{},quarters:[]},["—","—","nie jest aktywowany","Brak odczytu",true]],
  ["waiting",{...baseline,status:"WAITING",recovery_status:"NOT_APPLICABLE",expected_slot_start_utc:null,expected_quarters:0,channels:{},quarters:[]},["—","—","Oczekiwanie","Brak odczytu",false]],
  ["networkError",null,["—","—","Brak dostępu","Brak odczytu",false]],
];
function node(){const classes=new Set();return {textContent:"",hidden:true,children:[],classList:{toggle:(k,v)=>v?classes.add(k):classes.delete(k),contains:k=>classes.has(k)},replaceChildren(){this.children=[]},appendChild(n){this.children.push(n)}}}
(async()=>{
  for(let i=0;i<files.length;i++){
    const [html]=files[i],ids=Object.fromEntries([...html.matchAll(/\bid=["']([^"']+)["']/g)].map(m=>[m[1],node()]));
    for(const [name,data,want] of variants){
      let call=0;
      const ctx={document:{getElementById:id=>ids[id]||null,createElement:()=>node(),visibilityState:"visible",addEventListener(){}},setInterval(){},setTimeout,clearTimeout,AbortController,
        fetch:async(path,options)=>{call++;assert.equal(path,"./api/temperatures");assert.equal(options.cache,"no-store");if(!data)throw Error("offline");return {ok:true,json:async()=>data}}};
      vm.createContext(ctx);vm.runInContext(scripts[i],ctx);await new Promise(r=>setImmediate(r));
      assert.equal(call,1);assert.equal(ids.stRoomValue.textContent,want[0]);assert.equal(ids.stOutdoorValue.textContent,want[1]);
      assert(ids.stStatus.textContent.includes(want[2]));assert(ids.stOutdoorSlot.textContent.includes(want[3]));
      if(ids.legacyRoomCard)assert.equal(ids.legacyRoomCard.hidden,!want[4]);
      if(name==="bridged"){assert(ids.stRoomPublished.textContent.includes("odzysk 5 min"));assert(ids.stRows.children[0].children[1].textContent.includes("odzysk 5 min"))}
      if(name==="mismatch"){assert.equal(ids.stRows.children[0].children[2].textContent,"Brak");assert(ids.stOutdoorSlot.classList.contains("st-warning"))}
      if(name==="networkError")assert(ids.stWindow.textContent.includes("Nie można ustalić"));
      console.log(name,"PASS");
    }
  }
})().catch(err=>{console.error(err);process.exitCode=1});
