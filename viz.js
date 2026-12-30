/* Code Observatory / dependency projection and repository plate. Local only. */
(() => {
  "use strict";
  const esc = x => String(x ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
  const trunc = (x,n) => { x=String(x??""); return x.length>n?x.slice(0,Math.max(1,n-1))+"…":x; };
  const byPath = (a,b) => a<b?-1:a>b?1:0;
  const pathOf = s => s?.path || String(s?.id||"").split("#")[0];
  const rowsFor = (incoming,id) => incoming?.get(id)||[];
  const colors = { bad:"#e69b98", warn:"#dcbf78", violet:"#bda2d3", blue:"#79bad3", unknown:"#7a919a" };
  const nodes = (selected,symbolMap,incoming,evidence) => {
    const seen = new Set(), trace = Array.isArray(evidence?.trace)?evidence.trace:[];
    const reception = new Map(), after = new Map();
    for (const t of trace) {
      if (!symbolMap.has(t.sid)) continue;
      if (!reception.has(t.sid)) reception.set(t.sid,[]);
      reception.get(t.sid).push(t);
    }
    for (const t of Array.isArray(evidence?.traceAfter)?evidence.traceAfter:[]) {
      if (!symbolMap.has(t.sid)) continue;
      if (!after.has(t.sid)) after.set(t.sid,[]);
      after.get(t.sid).push(t);
    }
    const take = id => {if (id&&symbolMap.has(id)&&seen.size<15) seen.add(id);};
    if(selected?.id) take(selected.id);
    if(selected && (selected.id===evidence?.culprit)) {
      for(const id of reception.keys()) take(id);
      const core=Array.from(seen);
      for(const id of core) {
        const s=symbolMap.get(id);
        for(const c of (s.calls||[])) take(c.t);
      }
    } else if(selected) {
      for(const r of rowsFor(incoming,selected.id).slice(0,7)) take(r.sid);
      for(const c of selected.calls||[]) take(c.t);
      if(seen.size<6) {
        const neighbors=Array.from(seen);
        for(const id of neighbors) {
          if(id===selected.id) continue;
          for(const c of (symbolMap.get(id)?.calls||[])) {
            if(seen.size<6) take(c.t);
          }
        }
      }
    } else if(reception.size) {
      for(const id of reception.keys()) take(id);
    }
    const ids=Array.from(seen).sort(byPath);
    const groups=new Map();
    for(const id of ids) {
      for(const c of (symbolMap.get(id).calls||[])) {
        if(!seen.has(c.t)) continue;
        const key=JSON.stringify([id,c.t]);
        const g=groups.get(key)||{a:id,b:c.t,lines:[]};
        if(Number.isFinite(+c.l)&&!g.lines.includes(+c.l)) g.lines.push(+c.l);
        groups.set(key,g);
      }
    }
    return {ids,groups:Array.from(groups.values()),reception,after};
  };
  const shape = (kind,x,y) => {
    const color=colors[kind];
    if(kind==="bad") return '<path d="M'+x+' '+(y-5)+'l5 10h-10Z" fill="none" stroke="'+color+'" stroke-width="1.8"/><path d="M'+x+' '+(y-1)+'v3" stroke="'+color+'"/>';
    if(kind==="warn") return '<path d="M'+x+' '+(y-5)+'l5 5-5 5-5-5Z" fill="none" stroke="'+color+'" stroke-width="1.5"/>';
    if(kind==="violet") return '<path d="M'+(x-5)+' '+(y-3)+'h8v8h-8z M'+(x-2)+' '+(y-6)+'h8v8h-8z" fill="none" stroke="'+color+'" stroke-width="1.3"/>';
    if(kind==="blue") return '<circle cx="'+x+'" cy="'+y+'" r="3.7" fill="'+color+'"/>';
    return '<rect x="'+(x-3)+'" y="'+(y-3)+'" width="6" height="6" fill="none" stroke="'+color+'"/>';
  };
  function graph({selected,focus=false,modules=[],symbolMap=new Map(),incoming=new Map(),evidence=null}={}) {
    const data=nodes(selected,symbolMap,incoming,evidence);
    const {ids,groups,reception,after}=data;
    if(!ids.length) return {html:'<svg class="graph" viewBox="0 0 760 150" role="img" aria-label="No resolved relationships in the selected scope"><rect width="760" height="150" fill="#132c38"/><path d="M40 75H720" stroke="#55747e" stroke-dasharray="2 6"/><text x="380" y="68" fill="#c2d4d8" text-anchor="middle" font-size="14">No resolved symbol relationships</text><text x="380" y="90" text-anchor="middle" fill="#91a8b1" font-size="11">Choose a symbol to inspect its static neighbors.</text></svg>',caption:"No resolved symbol links in this scope."};
    const indeg = new Map(ids.map(id=>[id,0])), rank=new Map(ids.map(id=>[id,0]));
    const next=new Map(ids.map(id=>[id,[]]));
    for(const e of groups) if(e.a!==e.b) {
      indeg.set(e.b,indeg.get(e.b)+1);
      next.get(e.a).push(e.b);
    }
    const todo=ids.filter(id=>!indeg.get(id));
    const completed=new Set();
    // Acyclic portions receive topological levels. Cycles never manufacture
    // order: all remaining cyclic/blocked nodes share the next neutral level.
    while(todo.length) {
      const id=todo.shift();
      completed.add(id);
      for(const o of next.get(id)) {
        rank.set(o,Math.max(rank.get(o),rank.get(id)+1));
        indeg.set(o,indeg.get(o)-1);
        if(!indeg.get(o)) todo.push(o);
      }
    }
    let depth=Math.max(0,...[...completed].map(i=>rank.get(i)));
    if(completed.size<ids.length) {
      for(const id of ids) if(!completed.has(id)) rank.set(id,Math.min(3,depth+1));
      depth=Math.min(3,depth+1);
    }
    // Layers are layout only; edge directions preserve parsed caller/callee.
    let nc=Math.min(4,Math.max(1,depth+1));
    const layers=Array.from({length:nc},()=>[]);
    for(const id of ids) layers[Math.min(nc-1,rank.get(id))].push(id);
    const maxrows=Math.max(...layers.map(l=>l.length));
    const W=760, header=28, footer=34, height=Math.max(230,header+footer+maxrows*57);
    const body=height-header-footer;
    const gap=20, cell=(W-30-gap*(nc-1))/nc, boxw=Math.min(cell,190), boxh=48;
    const pos=new Map();
    for(let i=0;i<layers.length;i++) {
      // Sort by receipt/mismatch first; stable paths break ties.
      const idsHere=layers[i].sort((a,b)=>Number(reception.has(b))-Number(reception.has(a))||byPath(a,b));
      for(let j=0;j<idsHere.length;j++) {
        const x=15+i*(cell+gap)+(cell-boxw)/2;
        const y=header+(j+.5)*body/idsHere.length-boxh/2;
        pos.set(idsHere[j],{x,y,w:boxw,h:boxh});
      }
    }
    const edgeSvg=groups.map((e,i)=>{
      const a=pos.get(e.a),b=pos.get(e.b);
      const nearby=e.a===selected?.id||e.b===selected?.id;
      const both=reception.has(e.a)&&reception.has(e.b);
      const bright=both||nearby;
      const cl=focus&&!bright?"g-edge dim":"g-edge";
      const color=bright?"#6fabc3":"#617a85";
      const marker=bright?"arrow-visible":"arrow-context";
      let d;
      if(e.a===e.b) {
        d="M"+(a.x+a.w)+" "+(a.y+12)+"c20 -24 20 42 0 24";
      } else if(b.x>=a.x+a.w) {
        const x1=a.x+a.w,x2=b.x,y1=a.y+a.h/2,y2=b.y+b.h/2, mid=(x1+x2)/2;
        d="M"+x1+" "+y1+"C"+mid+" "+y1+" "+mid+" "+y2+" "+x2+" "+y2;
      } else if(Math.abs(a.x-b.x)<2) {
        const side=Math.min(W-5,a.x+a.w+10+(i%3)*4);
        d="M"+(a.x+a.w)+" "+(a.y+a.h/2)+"H"+side+"V"+(b.y+b.h/2)+"H"+(b.x+b.w);
      } else {
        const y=a.y-9-(i%4)*3;
        d="M"+(a.x+a.w/2)+" "+a.y+"V"+Math.max(18,y)+"H"+(b.x+b.w/2)+"V"+b.y;
      }
      return '<path class="'+cl+'" fill="none" stroke="'+color+'" stroke-width="1.2" stroke-dasharray="4 3" opacity="'+(bright?.85:.58)+'" marker-end="url(#'+marker+')" d="'+d+'"><title>'+esc('Static lexical call candidate: '+e.a+' → '+e.b+' · source line'+(e.lines.length===1?' ':'s ')+e.lines.sort((a,b)=>a-b).join(', ')+'. No execution claim for this edge.')+'</title></path>';
    }).join("");
    let countObserved=0, countMismatch=0;
    const nodeSvg=ids.map(id=>{
      const s=symbolMap.get(id),p=pos.get(id);
      const obs=reception.get(id)||[], repaired=after.get(id)||[];
      const bad=obs.some(t=>t.role==="mismatch");
      const kind=bad?"bad":obs.length?"blue":"unknown";
      if(obs.length) ++countObserved;
      if(bad) ++countMismatch;
      const color=colors[kind], sel=id===selected?.id;
      const isContext=!obs.length&&!sel;
      const cl="g-node"+((focus&&isContext)?" dim":"");
      const n=String(s.n||s.q||id);
      const file=pathOf(s).split("/").pop();
      const note=bad?"Mismatch · "+obs.length+" return"+(obs.length===1?"":"s"):obs.length?obs.length+" returned":"Unobserved";
      const tip=id+"\n"+note+(obs.length?"\nBefore: "+obs.map(t=>"L"+t.line+": "+t.value).join("\n"):"")+(repaired.length?"\nRepaired: "+repaired.map(t=>"L"+t.line+": "+t.value).join("\n"):"");
      const x=p.x, y=p.y, textx=x+18;
      const cap=Math.floor((p.w-31)/6.25), capsmall=Math.floor((p.w-23)/5.7);
      return '<g class="'+cl+'" role="button" tabindex="0" data-action="symbol" data-sid="'+esc(id)+'" aria-label="'+esc(id+"; "+note)+'"><title>'+esc(tip)+'</title><rect class="box" x="'+x+'" y="'+y+'" rx="4" width="'+p.w+'" height="'+p.h+'" stroke="'+(sel?"#f8e9c8":color)+'" stroke-width="'+(sel?2.2:1)+'" fill="'+(bad?"#47383d":sel?"#294854":"#193a47")+'"/>'+shape(kind,x+9,y+14)+'<text x="'+textx+'" y="'+(y+14)+'" fill="'+(bad?"#f0b9b5":"#e7f0ed")+'" font-size="11.5" font-weight="600">'+esc(trunc(n,cap))+'</text><text x="'+(x+8)+'" y="'+(y+29)+'" fill="#aabfc7" font-size="10.2">'+esc(trunc(file+":"+s.a,capsmall))+'</text><text x="'+(x+8)+'" y="'+(y+42)+'" fill="'+color+'" font-size="9.6">'+esc(note)+'</text>'+(sel?'<path d="M'+(x+p.w-8)+' '+(y+3)+'h5v5z" fill="#f8e9c8"/>':'')+'</g>';
    }).join("");
    const foot=height-16;
    const svg='<svg class="graph" viewBox="0 0 '+W+' '+height+'" role="group" aria-label="Static dependency projection with observed-return states"><title>Static call candidates with execution-return states</title><desc>Dashed arrows represent static call candidates; they do not attest that those edges executed. Click a symbol to inspect its source. Triangle means recorded mismatch; filled dot means recorded return; square outline means unobserved in this run.</desc><defs><pattern id="signal-grid" width="19" height="19" patternUnits="userSpaceOnUse"><path d="M19 0H0V19" stroke="#55717d" stroke-width=".35" fill="none" opacity=".23"/></pattern><marker id="arrow-visible" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L8 4L0 8Z" fill="#6fabc3"/></marker><marker id="arrow-context" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L8 4L0 8Z" fill="#617a85"/></marker></defs><rect width="'+W+'" height="'+height+'" fill="#132c38"/><rect width="'+W+'" height="'+height+'" fill="url(#signal-grid)"/><text x="16" y="15" fill="#a6bdc4" font-size="10.4" font-family="monospace">STATIC PROJECTION / '+ids.length+' SYMBOLS</text><text x="744" y="15" text-anchor="end" fill="#a6bdc4" font-size="10.4" font-family="monospace">'+groups.length+' LINKS · '+countMismatch+' MISMATCH'+(countMismatch===1?"":"ES")+'</text>'+edgeSvg+nodeSvg+'<path d="M16 '+(height-30)+'H744" stroke="#3a5460" stroke-width=".7"/><g font-size="10" font-family="monospace" fill="#b9ccd0"><path d="M17 '+foot+'h28" stroke="#7bb4c8" stroke-dasharray="4 3" stroke-width="1.4"/><text x="50" y="'+(foot+3)+'">Static call</text>'+shape("blue",157,foot)+'<text x="168" y="'+(foot+3)+'">Returned</text>'+shape("bad",264,foot)+'<text x="275" y="'+(foot+3)+'">Mismatch</text>'+shape("unknown",374,foot)+'<text x="385" y="'+(foot+3)+'">Unobserved</text><text x="744" y="'+(foot+3)+'" text-anchor="end">'+(focus?"X-ray active":"Context visible")+'</text></g></svg>';
    const caption="Static call links; "+countObserved+" of "+ids.length+" symbols have recorded returns in this run. Dashed arrows are not runtime call receipts.";
    // Do not shrink symbol text into a miniature poster on a narrow screen.
    // Keep graph-only scrolling rather than making the complete page overflow.
    const scroll = '<div class="graph-scroll" tabindex="0" aria-label="Scrollable dependency projection" style="max-height:370px;overflow:auto;scrollbar-width:thin">'+svg.replace('class="graph"','class="graph" style="min-width:670px;max-height:none;aspect-ratio:760 / '+height+';height:auto"')+'</div>';
    return {html:scroll,caption};
  }

  const plateState=new WeakMap();
  function plate(canvas,{modules=[],selectedPath="",focus=false,mode="status",statusFor=()=>"unknown",pick=()=>{},group}={}) {
    if(!canvas||!canvas.getContext) return;
    const mods=modules.slice().sort((a,b)=>byPath(a.path,b.path));
    const width=Math.max(280,Math.round(canvas.clientWidth||760));
    const height=Math.max(156,Math.round(canvas.clientHeight||164));
    const dpr=Math.min(2,Math.max(1,window.devicePixelRatio||1));
    canvas.width=Math.round(width*dpr); canvas.height=Math.round(height*dpr);
    const ctx=canvas.getContext("2d");
    ctx.setTransform(dpr,0,0,dpr,0,0);
    ctx.fillStyle="#142d39"; ctx.fillRect(0,0,width,height);
    const label=group && typeof group==="function"?group:(m=>String(m.path).split("/").slice(0,-1).join("/")||"root");
    const sourceLineCount=text=>{const t=String(text??"");return t? t.split(/\r\n|\n|\r/).length-(/\r\n$|[\r\n]$/.test(t)?1:0):0;};
    const ordered=mods.map(m=>({m,g:String(label(m)),lines:sourceLineCount(m.text),symbols:m.symbols?.length||0}));
    const gap=2, pad=7, header=17, rows=mods.length<=35?3:mods.length<=240?6:Math.min(14,Math.max(6,Math.ceil(mods.length/(width/9))));
    const cols=Math.max(1,Math.ceil(mods.length/rows)), cellW=(width-pad*2)/cols, cellH=(height-header-pad)/rows;
    const hits=[];
    ctx.font="10px monospace"; ctx.fillStyle="#b3c7cc";
    ctx.fillText(mods.length+" files · one tile each",pad,11);
    ctx.textAlign="right"; ctx.fillText("order: path ↗",width-pad,11); ctx.textAlign="left";
    let prevGroup="";
    let selectedIndex=0;
    for(let i=0;i<ordered.length;i++) {
      const {m,g,lines,symbols}=ordered[i], r=Math.floor(i/cols), c=i%cols;
      const x=pad+c*cellW,y=header+r*cellH;
      const w=Math.max(.8,cellW-gap),h=Math.max(2,cellH-gap);
      const raw=statusFor(m.path), kind=Object.hasOwn(colors,raw)?raw:"unknown";
      const selected=m.path===selectedPath, dim=focus&&kind==="unknown"&&!selected;
      if(selected) selectedIndex=i;
      ctx.fillStyle=dim?"#213b46":kind==="bad"?"#54373d":kind==="warn"?"#675b38":kind==="violet"?"#604d75":kind==="blue"?"#31566a":"#2d4956";
      ctx.fillRect(x,y,w,h);
      const style=colors[kind]; ctx.fillStyle=dim?"#50646c":style;
      const barSize=Math.max(1,Math.min(w-4,(w-4)*Math.log1p(lines)/Math.log1p(2200)));
      const symsize=Math.max(0,Math.min(w-4,(w-4)*Math.log1p(symbols)/Math.log1p(250)));
      if(w>=7&&h>=10) {
        ctx.fillRect(x+2,y+h-5,barSize,1.7);
        if(symbols) { ctx.fillStyle=dim?"#49646d":"#9eb7bf";ctx.fillRect(x+2,y+h-2.5,Math.max(1,symsize),1); }
      }
      if(w>=12&&h>=12) {
        ctx.strokeStyle=style;ctx.lineWidth=1;
        const xx=x+4,yy=y+5;
        if(kind==="bad"){ctx.beginPath();ctx.moveTo(xx,yy-3);ctx.lineTo(xx+3,yy+2);ctx.lineTo(xx-3,yy+2);ctx.closePath();ctx.stroke();}
        else if(kind==="violet"){ctx.strokeRect(xx-2,yy-2,4,4);ctx.strokeRect(xx,yy-4,4,4);}
        else if(kind==="warn"){ctx.beginPath();ctx.moveTo(xx,yy-3);ctx.lineTo(xx+3,yy);ctx.lineTo(xx,yy+3);ctx.lineTo(xx-3,yy);ctx.closePath();ctx.stroke();}
        else if(kind==="blue"){ctx.beginPath();ctx.arc(xx,yy,2,0,Math.PI*2);ctx.fill();}
        if(g!==prevGroup&&w>=39) {ctx.fillStyle="#c4d1d5";ctx.font="8.5px monospace";ctx.fillText(trunc(g.split("/").pop(),Math.floor((w-11)/5)),x+8,y+9);}
      }
      if(g!==prevGroup) {
        ctx.strokeStyle="#849da7"; ctx.lineWidth=1; ctx.beginPath();ctx.moveTo(x-.8,y);ctx.lineTo(x-.8,y+h);ctx.stroke();
      }
      if(selected) {
        ctx.strokeStyle="#fff1bd";ctx.lineWidth=1.6;ctx.strokeRect(x-.3,y-.3,w+.6,h+.6);
      }
      prevGroup=g;
      hits.push({x,y,w:cellW,h:cellH,path:m.path,kind,lines,symbols});
    }
    const wording={bad:"Mismatch/failure",warn:"Warning/hypothesis",violet:"Overlapping edits",blue:"Observed/data flow",unknown:"Unknown/unobserved"};
    const describe=i=>{const z=hits[i];return z?z.path+" · "+z.lines+" lines · "+z.symbols+" symbols · "+wording[z.kind]:"No files";};
    const state={hits,index:selectedIndex,width,height,cols,describe,pick};
    plateState.set(canvas,state);
    canvas.setAttribute("tabindex","0");
    canvas.setAttribute("role","img");
    canvas.setAttribute("aria-label","Repository plate. "+mods.length+" files, sorted by path, one tile per file. Use arrow keys to browse and Enter to select. "+describe(selectedIndex));
    canvas.title=describe(selectedIndex);
    const loc=(e,s)=>{
      const b=canvas.getBoundingClientRect(),x=(e.clientX-b.left)*(s.width/(b.width||s.width)),y=(e.clientY-b.top)*(s.height/(b.height||s.height));
      return s.hits.findIndex(h=>x>=h.x&&x<h.x+h.w&&y>=h.y&&y<h.y+h.h);
    };
    canvas.onpointermove=e=>{let s=plateState.get(canvas),i=loc(e,s);canvas.title=s.describe(i);};
    canvas.onclick=e=>{let s=plateState.get(canvas),i=loc(e,s);if(i>=0)s.pick(s.hits[i].path);};
    canvas.onkeydown=e=>{
      const s=plateState.get(canvas);
      const del={ArrowLeft:-1,ArrowRight:1,ArrowUp:-s.cols,ArrowDown:s.cols};
      if(Object.hasOwn(del,e.key)) {
        e.preventDefault();s.index=Math.max(0,Math.min(s.hits.length-1,s.index+del[e.key]));
        if(s.hits[s.index]) s.pick(s.hits[s.index].path);
      } else if(e.key==="Enter"||e.key===" ") {
        e.preventDefault();if(s.hits[s.index]) s.pick(s.hits[s.index].path);
      }
    };
    return {count:hits.length,describe:(x,y)=>{const i=hits.findIndex(h=>x>=h.x&&x<h.x+h.w&&y>=h.y&&y<h.y+h.h);return describe(i);}};
  }
  window.ObservatoryViz={graph,plate};
})();
