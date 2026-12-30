/* Run with node test_viz.js; optional engine fixture indexed with Python stdlib. */
"use strict";
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const {spawnSync}=require("node:child_process");
const context={window:{devicePixelRatio:1}};
vm.createContext(context);
vm.runInContext(fs.readFileSync("viz.js","utf8"),context);
const viz=context.window.ObservatoryViz;
let assertions=0;
const check=(v,msg)=>{++assertions;assert.ok(v,msg);};
const exe=process.env.PYTHON||"python";
const run=spawnSync(exe,["-B","-c","from indexer import index; import json; print(json.dumps(index('lab-output/repo')))"],{encoding:"utf8",maxBuffer:64*1024*1024,timeout:60000});
if(run.status!==0) throw Error(run.error||run.stderr);
const data=JSON.parse(run.stdout), evidence=JSON.parse(fs.readFileSync("lab-output/evidence.json","utf8")).case;
const mods=data.modules,symbolMap=new Map(),incoming=new Map();
for(const m of mods) for(const s of m.symbols) {
  symbolMap.set(s.id,{...s,path:m.path});
  for(const c of s.calls) if(c.t) {
    if(!incoming.has(c.t)) incoming.set(c.t,[]);
    incoming.get(c.t).push({sid:s.id,l:c.l,n:c.n});
  }
}
const selected=symbolMap.get(evidence.culprit);
const g=viz.graph({selected,focus:true,modules:mods,symbolMap,incoming,evidence});
const observedIds=new Set(evidence.trace.map(t=>t.sid));
check(observedIds.size===6,"actual case reports 6 observed symbols");
check(g.caption.includes("6 of 8"),g.caption);
check(g.caption.includes("not runtime call receipts"),"distinguishes static relations");
check(g.html.includes("7 LINKS · 2 MISMATCHES"),"7 actual static links, 2 recorded mismatch nodes");
check(g.html.includes('class="g-node dim"')&&g.html.includes("commerce/audit.py#record_unhandled"),"unobserved audit context remains inspectable, dimmed");
check(g.html.includes("delivery:delivery-B")&&g.html.includes("refund:rf-048"),"actual comparison values in node details");
check(g.html.includes('role="button" tabindex="0" data-action="symbol"'),"nodes keyboard accessible");
for(const id of observedIds) check(g.html.includes('data-sid="'+id+'"'),"observed symbol navigable: "+id);
const u=viz.graph({selected,focus:false,modules:mods,symbolMap,incoming,evidence});
check(!u.html.includes('class="g-node dim"'),"toggle restores contextual nodes");
const inspect=viz.graph({selected:symbolMap.get("commerce/audit.py#record_unhandled"),focus:false,modules:mods,symbolMap,incoming,evidence});
check(inspect.html.includes("Unobserved")&&!inspect.html.includes("Mismatch ·")&&inspect.html.includes("commerce/webhooks.py#handle_delivery"),"switch to unobserved symbol keeps correct neighbors without invented mismatch");
const one={id:'outer"><script>bad()</script>#x',n:"<img>",a:1,b:1,calls:[]};
const h=viz.graph({selected:one,symbolMap:new Map([[one.id,one]])});
check(!h.html.includes("<script>")&&!h.html.includes("<img>")&&h.html.includes("&lt;img&gt;"),"escape hostile content");
check(viz.graph({}).caption.includes("No resolved"),"empty state");
const ops=[];
const ctx=new Proxy({},{
  get(target,k){if(k in target)return target[k];const f=(...a)=>{ops.push([k,...a]);};target[k]=f;return f;},
  set(target,k,v){target[k]=v;return true;}
});
const actions=[];
const canvas={clientWidth:800,clientHeight:164,getContext:()=>ctx,getBoundingClientRect:()=>({left:0,top:0,width:800,height:164}),setAttribute:(k,v)=>{canvas[k]=v;}};
const palette=p=>p==="commerce/keys.py"?"bad":p==="commerce/audit.py"?"unknown":"violet";
const plate=viz.plate(canvas,{modules:mods,selectedPath:"commerce/keys.py",focus:true,statusFor:palette,pick:p=>actions.push(p)});
check(plate.count===mods.length,"all files mapped exactly once");
check(canvas["aria-label"].includes(mods.length+" files"),"accessible count");
check(plate.describe(8,18).includes("commerce/__init__.py"),"stable path-sorted first tile");
canvas.onclick({clientX:8,clientY:18});
check(actions.pop()==="commerce/__init__.py","click navigates exact module");
canvas.onkeydown({key:"Enter",preventDefault(){}});
check(actions.pop()==="commerce/keys.py","selected tile keyboard navigates");
canvas.onkeydown({key:"ArrowLeft",preventDefault(){}});
check(actions.pop()==="commerce/audit.py","keyboard moves to adjacent path");
const sorted=mods.map(m=>m.path).sort();
check(canvas["aria-label"].includes("commerce/keys.py"),"plate identifies selected module");
check(ops.some(op=>op[0]==="strokeRect"),"noncolor status/selection shapes");
console.log("PASS",assertions,"assertions; real case rendered", observedIds.size,"observed symbols;",mods.length,"file tiles.");
