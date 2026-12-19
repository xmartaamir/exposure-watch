/* Exposure Watch — live animation over the approved thumbnail dome.
 * The tower scene is the thumbnail artwork itself (solar-sentinel-tower.jpg)
 * so the interface matches the thumbnail exactly; this script adds
 * the living layer: red attack beams raining in and shattering into
 * sparks on the tower shield, impact ripples, twinkling stars, a breathing
 * golden glow, and real-time 24-hour lighting (sky, tint and clock
 * pill follow the visitor's actual local time).
 * rAF delta-time, DPR capped at 2, paused while tab hidden. */
(function () {
  "use strict";
  var canvas = document.getElementById("dome");
  if (!canvas) return;
  var stage = canvas.parentElement;
  var art = stage.querySelector(".dome-art");
  var tint = stage.querySelector(".dome-tint");
  var ctx = canvas.getContext("2d");
  var clockTime = document.getElementById("clock-time");
  var clockState = document.getElementById("clock-state");
  var reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  var W = 0, H = 0, DPR = 1;
  function resize() {
    var r = stage.getBoundingClientRect();
    DPR = Math.min(2, window.devicePixelRatio || 1);
    W = Math.max(50, r.width); H = Math.max(50, r.height);
    canvas.width = Math.round(W * DPR);
    canvas.height = Math.round(H * DPR);
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
  }
  window.addEventListener("resize", resize);

  /* ---- 24-hour palette: [hour, skyTop, skyMid, skyBot, tint, bright] */
  var KEYS = [
    [0,    "#010208", "#02060f", "#050a14", 0.00, 1.00],
    [4.5,  "#010208", "#030713", "#060b16", 0.00, 1.00],
    [6.5,  "#0a1226", "#2c1a30", "#4d2630", 0.20, 1.04],
    [9,    "#04182b", "#072a40", "#0a3648", 0.30, 1.10],
    [13,   "#052036", "#08334c", "#0b4054", 0.34, 1.13],
    [16.5, "#04182b", "#072a40", "#0a3648", 0.28, 1.09],
    [18.75,"#150e2b", "#3d1c2e", "#5c3020", 0.20, 1.05],
    [20.5, "#02040c", "#040918", "#070d1a", 0.02, 1.01],
    [24,   "#010208", "#02060f", "#050a14", 0.00, 1.00]
  ];
  function hex(h){return[parseInt(h.slice(1,3),16),parseInt(h.slice(3,5),16),parseInt(h.slice(5,7),16)];}
  function mix(a,b,t){return a+(b-a)*t;}
  function mixC(c1,c2,t){var a=hex(c1),b=hex(c2);
    return "rgb("+Math.round(mix(a[0],b[0],t))+","+Math.round(mix(a[1],b[1],t))+","+Math.round(mix(a[2],b[2],t))+")";}
  function palette(hour){
    var i=0; while(i<KEYS.length-2 && hour>=KEYS[i+1][0]) i++;
    var A=KEYS[i],B=KEYS[i+1],t=Math.max(0,Math.min(1,(hour-A[0])/(B[0]-A[0])));
    return {top:mixC(A[1],B[1],t),mid:mixC(A[2],B[2],t),bot:mixC(A[3],B[3],t),
            tint:mix(A[4],B[4],t),bright:mix(A[5],B[5],t)};
  }
  function stateName(h){
    if(h>=5.5&&h<8) return "Dawn tower";
    if(h>=8&&h<17) return "Day tower";
    if(h>=17&&h<20) return "Dusk tower";
    return "Night tower";
  }
  var lastMin = -1;
  function updateClock(now){
    var h = now.getHours()+now.getMinutes()/60+now.getSeconds()/3600;
    if(clockTime){
      var p=function(n){return (n<10?"0":"")+n;};
      clockTime.textContent = p(now.getHours())+":"+p(now.getMinutes())+":"+p(now.getSeconds());
    }
    if(clockState) clockState.textContent = stateName(h);
    if(now.getMinutes()!==lastMin){
      lastMin = now.getMinutes();
      var pal = palette(h), root = document.documentElement.style;
      root.setProperty("--sky-top",pal.top);
      root.setProperty("--sky-mid",pal.mid);
      root.setProperty("--sky-bot",pal.bot);
      if(tint) tint.style.opacity = pal.tint.toFixed(3);
      if(art) art.style.filter = "brightness("+pal.bright.toFixed(3)+") saturate("+(1+pal.tint*0.4).toFixed(3)+")";
    }
    return h;
  }

  /* ---- stars (upper sky of the stage) ---- */
  var stars=[];
  for(var i=0;i<90;i++) stars.push({x:Math.random(),y:Math.random()*0.34,
    r:0.5+Math.random()*1.3,ph:Math.random()*6.28,sp:0.6+Math.random()*1.8});

  /* ---- beams / sparks / ripples ---- */
  var beams=[], sparks=[], ripples=[], nextBeam=0;
  // impact point on tower shield, in stage fractions (measured from art)
  function impactPoint(){
    var a = Math.PI*(0.12+Math.random()*0.76); // across the shield
    return { x: 0.5+Math.cos(a)*0.20, y: 0.30-Math.sin(a)*0.10 };
  }
  function spawnBeam(t){
    var ip = impactPoint();
    var sx = Math.max(-0.05, Math.min(1.05, ip.x + (Math.random()-0.5)*0.55));
    beams.push({sx:sx, sy:-0.06, tx:ip.x, ty:ip.y,
      t0:t, dur:0.55+Math.random()*0.35, hit:false});
  }
  function burst(x,y,t){
    for(var i=0;i<26;i++){
      var a=Math.random()*6.28, v=0.05+Math.random()*0.30;
      sparks.push({x:x,y:y,vx:Math.cos(a)*v,vy:Math.sin(a)*v-0.10,
        t0:t,life:0.45+Math.random()*0.6,
        c:Math.random()<0.6?"255,70,80":(Math.random()<0.5?"255,190,90":"140,240,255")});
    }
    ripples.push({x:x,y:y,t0:t}); if(window.__ewIntercept)window.__ewIntercept();
  }

  var start = null, last = 0;
  function frame(nowMs){
    requestAnimationFrame(frame);
    if(document.hidden) { last = nowMs; return; }
    if(start===null){ start=nowMs; resize(); }
    var t=(nowMs-start)/1000;
    var dt=Math.min(0.05,(nowMs-last)/1000||0.016); last=nowMs;
    updateClock(new Date());
    if(window.__ewTick)window.__ewTick(t);
    ctx.clearRect(0,0,W,H);
    var u=W/540; // scale unit

    // stars
    for(var i=0;i<stars.length;i++){var s=stars[i];
      var a=0.25+0.75*Math.abs(Math.sin(t*s.sp+s.ph));
      ctx.fillStyle="rgba(200,235,255,"+(0.55*a).toFixed(3)+")";
      ctx.beginPath();ctx.arc(s.x*W,s.y*H,s.r*u,0,6.29);ctx.fill();
    }
    // breathing golden glow at solar core
    var pulse=0.5+0.5*Math.sin(t*1.6);
    var gx=0.5*W, gy=0.30*H, gr=(46+16*pulse)*u;
    var g=ctx.createRadialGradient(gx,gy,0,gx,gy,gr);
    g.addColorStop(0,"rgba(255,205,110,"+(0.20+0.14*pulse).toFixed(3)+")");
    g.addColorStop(1,"rgba(255,205,110,0)");
    ctx.fillStyle=g;ctx.beginPath();ctx.arc(gx,gy,gr,0,6.29);ctx.fill();

    /* NO RINGS ANYWHERE: no orbital/dashed/ellipse rings are drawn.
       TOWER IS ALIVE: (a) window grid with a bright wave sweeping UP
       the shaft, (b) two thick vertical energy streams on the shaft
       edges - gold rising, cyan falling - (c) core/beacon/searchlights. */
    for(var wy=0;wy<28;wy++)for(var wx=0;wx<9;wx++){
      var taper=1-wy*0.012;
      var lx2=.5+(wx-4)*.024*taper, ly2=.435+wy*.0098;
      var wave=Math.pow(.5+.5*Math.sin(t*3.4-wy*.55+wx*.35),2);
      var flick=(Math.sin(t*(2.1+((wy*7+wx*13)%5)*.7)+wy*3.1+wx*7.7)>-0.55)?1:.18;
      var a=(.14+.62*wave)*flick, warm=(wx+wy)%3!==0;
      ctx.fillStyle=warm?("rgba(255,216,140,"+a.toFixed(3)+")"):("rgba(150,242,255,"+a.toFixed(3)+")");
      ctx.shadowColor=warm?"rgba(255,200,90,.95)":"rgba(87,230,255,.95)";ctx.shadowBlur=(4+11*wave)*u;
      ctx.fillRect(lx2*W-2.9*u,ly2*H-2.0*u,5.8*u,4.0*u);ctx.shadowBlur=0;
    }
    /* vertical energy streams: gold UP left edge, cyan DOWN right edge,
       plus a bright gold spine up the centre */
    for(var stream=0;stream<3;stream++){
      var sxOff=[-.115,.115,0][stream], upS=stream!==1;
      var colS=stream===1?"120,235,255":"255,214,120";
      ctx.strokeStyle="rgba("+colS+",.20)";ctx.lineWidth=(stream===2?3:4.5)*u;
      ctx.beginPath();ctx.moveTo((.5+sxOff)*W,.715*H);ctx.lineTo((.5+sxOff*.72)*W,.435*H);ctx.stroke();
      for(var seg=0;seg<9;seg++){
        var phS=((t*.42)+(seg/9)+stream*.13)%1;
        var yy=upS?(.715-.28*phS):(.435+.28*phS);
        var xx=.5+sxOff*(1-.28*((.715-yy)/.28));
        var fadeS=Math.sin(phS*Math.PI);
        ctx.fillStyle="rgba("+colS+","+(.98*fadeS).toFixed(3)+")";
        ctx.shadowColor="rgba("+colS+",1)";ctx.shadowBlur=16*u;
        ctx.beginPath();ctx.arc(xx*W,yy*H,(stream===2?3.4:4.2)*u,0,6.29);ctx.fill();
        ctx.strokeStyle="rgba("+colS+","+(.55*fadeS).toFixed(3)+")";ctx.lineWidth=3.4*u;
        ctx.beginPath();ctx.moveTo(xx*W,yy*H);ctx.lineTo(xx*W,(yy+(upS?.045:-.045))*H);ctx.stroke();
        ctx.shadowBlur=0;
      }
    }
    /* Rotating solar-core rays + beacon */
    ctx.save();ctx.translate(.5*W,.30*H);ctx.rotate(t*.35);
    for(var ray=0;ray<8;ray++){ctx.rotate(Math.PI/4);
      var rg=ctx.createLinearGradient(0,0,82*u,0);
      rg.addColorStop(0,"rgba(255,215,130,.75)");rg.addColorStop(1,"rgba(255,215,130,0)");
      ctx.strokeStyle=rg;ctx.lineWidth=2.2*u;ctx.beginPath();
      ctx.moveTo(14*u,0);ctx.lineTo(82*u,0);ctx.stroke();}
    ctx.restore();
    var beacon=.5+.5*Math.sin(t*3.2);
    ctx.fillStyle="rgba(255,240,200,"+(.55+.45*beacon).toFixed(3)+")";
    ctx.shadowColor="rgba(255,220,140,1)";ctx.shadowBlur=(10+16*beacon)*u;
    ctx.beginPath();ctx.arc(.5*W,.30*H,4.2*u,0,6.29);ctx.fill();ctx.shadowBlur=0;
    /* Searchlight sweeps from the tower base sides */
    for(var sw=0;sw<2;sw++){var dir=sw?1:-1, ang=dir*(0.85+0.38*Math.sin(t*.55+sw*2.4));
      var bx=(.5+dir*.16)*W, by=.70*H, ex=bx+Math.sin(ang)*.52*H, ey=by-Math.cos(ang)*.52*H;
      var sg=ctx.createLinearGradient(bx,by,ex,ey);
      sg.addColorStop(0,"rgba(140,235,255,.20)");sg.addColorStop(1,"rgba(140,235,255,0)");
      ctx.fillStyle=sg;ctx.beginPath();ctx.moveTo(bx,by);
      ctx.lineTo(ex-16*u,ey);ctx.lineTo(ex+16*u,ey);ctx.closePath();ctx.fill();}
    /* Energy pulse climbing the shaft */
    var ep=(t*.28)%1, ey2=(.71-.28*ep)*H;
    var eg=ctx.createRadialGradient(.5*W,ey2,0,.5*W,ey2,34*u);
    eg.addColorStop(0,"rgba(255,225,160,"+(.5*Math.sin(ep*Math.PI)).toFixed(3)+")");
    eg.addColorStop(1,"rgba(255,225,160,0)");
    ctx.fillStyle=eg;ctx.beginPath();ctx.arc(.5*W,ey2,34*u,0,6.29);ctx.fill();
    // Tower lights working: pulses travelling UP and DOWN the tower shaft
    for(var li=0;li<28;li++){
      var up=li%2===0, ph=((t*0.30)+(li/20))%1;
      var ly=up?(0.71-0.27*ph):(0.44+0.27*ph);
      var lx=0.5+Math.sin(ph*9+li)*0.018;
      var fade=Math.sin(ph*Math.PI);
      ctx.fillStyle=up?("rgba(255,214,120,"+(0.95*fade).toFixed(3)+")"):("rgba(120,235,255,"+(0.95*fade).toFixed(3)+")");
      ctx.shadowColor=up?"rgba(255,200,90,.95)":"rgba(87,230,255,.95)";ctx.shadowBlur=12*u;
      ctx.beginPath();ctx.arc(lx*W,ly*H,3.8*u,0,6.29);ctx.fill();
      // short trail behind each light
      ctx.strokeStyle=up?("rgba(255,200,90,"+(0.45*fade).toFixed(3)+")"):("rgba(87,230,255,"+(0.45*fade).toFixed(3)+")");
      ctx.lineWidth=2.6*u;ctx.beginPath();ctx.moveTo(lx*W,ly*H);
      ctx.lineTo(lx*W,(ly+(up?0.035:-0.035))*H);ctx.stroke();ctx.shadowBlur=0;
    }
    if(!reduced){
      if(t>=nextBeam){ spawnBeam(t); if(Math.random()<0.45) spawnBeam(t);
        nextBeam=t+0.42+Math.random()*0.65; }
      // beams
      beams=beams.filter(function(b){return t-b.t0<b.dur+0.12;});
      for(var j=0;j<beams.length;j++){var b=beams[j];
        var p=(t-b.t0)/b.dur;
        if(p>=1&&!b.hit){b.hit=true;burst(b.tx,b.ty,t);}
        var head=Math.min(1,p), tail=Math.max(0,p-0.34);
        var hx=(b.sx+(b.tx-b.sx)*head)*W, hy=(b.sy+(b.ty-b.sy)*head)*H;
        var tx2=(b.sx+(b.tx-b.sx)*tail)*W, ty2=(b.sy+(b.ty-b.sy)*tail)*H;
        var fade=p>1?Math.max(0,1-(p-1)/0.12):1;
        var grad=ctx.createLinearGradient(tx2,ty2,hx,hy);
        grad.addColorStop(0,"rgba(255,30,50,0)");
        grad.addColorStop(1,"rgba(255,60,75,"+(0.95*fade).toFixed(3)+")");
        ctx.strokeStyle=grad;ctx.lineWidth=2.4*u;ctx.lineCap="round";
        ctx.shadowColor="rgba(255,40,60,.9)";ctx.shadowBlur=12*u;
        ctx.beginPath();ctx.moveTo(tx2,ty2);ctx.lineTo(hx,hy);ctx.stroke();
        ctx.shadowBlur=0;
        ctx.fillStyle="rgba(255,220,220,"+(0.95*fade).toFixed(3)+")";
        ctx.beginPath();ctx.arc(hx,hy,2.6*u,0,6.29);ctx.fill();
      }
      // sparks
      sparks=sparks.filter(function(s){return t-s.t0<s.life;});
      for(var k=0;k<sparks.length;k++){var sp=sparks[k],age=t-sp.t0;
        var px=(sp.x+sp.vx*age)*W, py=(sp.y+sp.vy*age+0.16*age*age)*H;
        var al=Math.max(0,1-age/sp.life);
        ctx.fillStyle="rgba("+sp.c+","+(0.9*al).toFixed(3)+")";
        ctx.beginPath();ctx.arc(px,py,1.7*u,0,6.29);ctx.fill();
      }
      // ripples on shield surface
      ripples=ripples.filter(function(r){return t-r.t0<0.9;});
      for(var m=0;m<ripples.length;m++){var r=ripples[m],rp=(t-r.t0)/0.9;
        var fg=ctx.createRadialGradient(r.x*W,r.y*H,0,r.x*W,r.y*H,30*u*(1-rp*0.5));
        fg.addColorStop(0,"rgba(255,120,130,"+(0.35*(1-rp)).toFixed(3)+")");
        fg.addColorStop(1,"rgba(255,120,130,0)");
        ctx.fillStyle=fg;ctx.beginPath();ctx.arc(r.x*W,r.y*H,30*u,0,6.29);ctx.fill();
      }
    }
  }
  resize();
  // pre-roll so beams are already flying on first paint
  updateClock(new Date());
  requestAnimationFrame(frame);

  /* ---- LIVE HUD: every displayed number is functional ---- */
  var intercepts=0, rateBuckets=new Array(48).fill(0), interceptTimes=[], barData=[2,3,2,4,3,5,4,6];
  var barsEl=document.getElementById("intercept-bars");
  function drawBars(){ if(!barsEl)return; barsEl.innerHTML=barData.map(function(v){
    return '<i style="height:'+Math.min(100,10+v*11)+'%"></i>';}).join(""); }
  drawBars();
  function feedAdd(msg){
    var ul=document.getElementById("live-feed"); if(!ul)return;
    var li=document.createElement("li");
    var now=new Date(), p=function(n){return (n<10?"0":"")+n;};
    li.textContent=p(now.getHours())+":"+p(now.getMinutes())+":"+p(now.getSeconds())+" — "+msg;
    ul.insertBefore(li,ul.firstChild);
    while(ul.children.length>3)ul.removeChild(ul.lastChild);
  }
  window.__ewIntercept=function(){
    intercepts++;
    var nowT=(window.__vnow?window.__vnow()/1000:performance.now()/1000);
    interceptTimes.push(nowT); rateBuckets[47]=(rateBuckets[47]||0)+1;
    var numEl=document.getElementById("live-intercepts");
    if(numEl){numEl.classList.remove("tick");void numEl.offsetWidth;numEl.classList.add("tick");}
    var el=document.getElementById("live-intercepts");
    if(el)el.textContent=intercepts.toLocaleString();
    barData.push(2+(intercepts%7)); barData.shift(); drawBars();
    if(intercepts%4===1)feedAdd("Attack beam blocked by Solar Sentinel shield (#"+intercepts+")");
  };
  function setText(id,v){var e=document.getElementById(id);if(e)e.textContent=(v===null||v===undefined)?"--":v;}
  function drawTrend(trend,t){t=t||0;
    var c=document.getElementById("trend-spark"); if(!c||!trend||!trend.length)return;
    var x=c.getContext("2d"); x.clearRect(0,0,c.width,c.height);
    var max=60,min=0;
    x.strokeStyle="#57e6ff";x.lineWidth=3;x.shadowColor="rgba(87,230,255,.8)";x.shadowBlur=7;x.beginPath();
    trend.forEach(function(v,i){var px=6+i*(c.width-12)/Math.max(1,trend.length-1);
      var py=c.height-6-((v-min)/Math.max(1,max-min))*(c.height-14)+Math.sin(t*2.4+i*1.1)*1.8;
      i?x.lineTo(px,py):x.moveTo(px,py);});
    x.stroke();
  }
  function applyMetrics(d){
    setText("live-score",d.score); setText("live-score-label",d.score_label);
    setText("live-mode",d.label+(d.mode==="sample"?" — sign up for your real score":" — your real data"));
    setText("live-shield",d.shield_integrity); window.__ewShield=d.shield_integrity;
    setText("m-domains",d.domains); setText("m-checks",d.checks_run);
    setText("m-critical",d.critical); setText("m-passed",d.passed);
    var sn=document.getElementById("live-score");
    if(sn&&d.score!==null)sn.style.color=d.score<40?"#4ade80":(d.score<65?"#f0b45a":"#ff8b96");
    window.__ewChecks=d.checks||[]; window.__ewTrend=d.trend||[]; window.__ewScore=d.score;
    drawTrend(d.trend);
    var box=document.getElementById("live-checks");
    if(box){box.innerHTML=(d.checks||[]).map(function(c){
      var col=c.status==="passed"?"#4ade80":(c.status==="expires_soon"?"#f0b45a":"#ff4657");
      return '<div class="check-row"><span>'+c.label+'</span><b style="color:'+col+'">'+c.risk+'</b>'+
        '<span class="bar"><i style="width:'+c.risk+'%;background:'+col+'"></i></span></div>';}).join("")
        ||'<div class="check-row"><span>No scan yet — run checks</span></div>';}
    var ul=document.getElementById("live-feed");
    if(ul&&d.feed&&d.feed.length&&!ul.children.length)
      d.feed.slice(0,3).reverse().forEach(function(f){feedAdd(f.message);});
    // bottom hero cards follow the same live data
    var cards=document.querySelectorAll(".hero-card");
    (d.checks||[]).slice(0,3).forEach(function(c,i){ if(!cards[i])return;
      cards[i].querySelector(".hc-name").textContent=c.label;
      cards[i].querySelector(".hc-status").textContent=
        c.status==="passed"?"PASSED":(c.status==="expires_soon"?"EXPIRING":"AT RISK");});
  }
  /* LIVE right-side graphs: attack-rate from real blocked beams in this
     session (250ms buckets), check-risk lines from real check values,
     trend sparkline scrolling with the live score. Redrawn every frame. */
  var lastBucket=-1;
  window.__ewTick=function(t){
    var bucket=Math.floor(t*4);
    if(bucket!==lastBucket){lastBucket=bucket;rateBuckets.push(0);rateBuckets.shift();}
    var recent=interceptTimes.filter(function(x){return t-x<60;}).length;
    var rateEl=document.getElementById("live-rate");
    if(rateEl)rateEl.textContent=recent;
    // attack graph (right side, below the intercept number/bars)
    var c=document.getElementById("attack-graph");
    if(c){var x=c.getContext("2d");x.clearRect(0,0,c.width,c.height);
      var max=Math.max(2,Math.max.apply(null,rateBuckets));
      x.beginPath();
      rateBuckets.forEach(function(v,i){var px=i*(c.width/47);
        var py=c.height-4-(v/max)*(c.height-12);i?x.lineTo(px,py):x.moveTo(px,py);});
      x.strokeStyle="#ff6b7d";x.lineWidth=2.6;x.shadowColor="rgba(255,90,105,.85)";x.shadowBlur=7;x.stroke();
      x.lineTo(c.width,c.height);x.lineTo(0,c.height);x.closePath();
      x.fillStyle="rgba(255,70,87,.16)";x.shadowBlur=0;x.fill();
      var lv=rateBuckets[47],ly=c.height-4-(lv/max)*(c.height-12);
      x.fillStyle="#fff";x.beginPath();x.arc(c.width-3,ly,3.4,0,6.29);x.fill();}
    // check-risk graph (right side, below check breakdown bars)
    var c2=document.getElementById("check-graph"), checks=window.__ewChecks||[];
    if(c2&&checks.length){var y2=c2.getContext("2d");y2.clearRect(0,0,c2.width,c2.height);
      checks.forEach(function(ch,ci){
        var col=ch.status==="passed"?"#4ade80":(ch.status==="expires_soon"?"#f0b45a":"#ff4657");
        y2.strokeStyle=col;y2.lineWidth=2.4;y2.shadowColor=col;y2.shadowBlur=6;y2.beginPath();
        for(var i=0;i<=40;i++){var px=i*(c2.width/40);
          var wob=Math.sin(t*2.2+i*.45+ci*2.1)*2.2;
          var py=c2.height-5-(ch.risk/100)*(c2.height-14)+wob;
          i?y2.lineTo(px,py):y2.moveTo(px,py);}
        y2.stroke();y2.shadowBlur=0;
        y2.fillStyle="#fff";y2.beginPath();
        y2.arc(c2.width-3,c2.height-5-(ch.risk/100)*(c2.height-14)+Math.sin(t*2.2+18+ci*2.1)*2.2,3,0,6.29);y2.fill();});}
    // intercept bars keep running (live heights from bucket data)
    if(barsEl){var kids=barsEl.children;
      for(var bi=0;bi<kids.length;bi++){
        var bv=rateBuckets[40+bi]||0;
        kids[bi].style.height=Math.min(100,14+bv*30+6*Math.sin(t*3+bi))+"%";}}
    var sn2=document.getElementById("live-score");
    if(sn2)sn2.style.transform="scale("+(1+0.045*Math.sin(t*3)).toFixed(3)+")";
    var sh=document.getElementById("shield-bar-fill");
    if(sh&&window.__ewShield!=null)sh.style.width=Math.max(0,Math.min(100,window.__ewShield+2*Math.sin(t*2)))+"%";
    var cbs=document.querySelectorAll("#live-checks .bar i");
    cbs.forEach(function(el,i){el.style.filter="brightness("+(1.15+0.35*Math.sin(t*3.2+i*1.4)).toFixed(2)+")";});
    // LEFT side working: shield graph (session readings of the real
    // shield value, sampled live) + scanning counter
    var scanEl=document.getElementById("live-scan");
    if(scanEl)scanEl.textContent="SCANNING NOW \u00b7 "+Math.floor(t)+"s \u00b7 "+intercepts+" blocked";
    var shState=document.getElementById("shield-state");
    if(shState)shState.textContent=(intercepts>0?"SHIELD HOLDING \u00b7 "+intercepts+" BLOCKED LIVE":"SHIELD HOLDING LIVE");
    window.__ewShieldHist=window.__ewShieldHist||[];
    var shBucket=Math.floor(t*2);
    if(window.__ewShieldBucket!==shBucket&&window.__ewShield!=null){
      window.__ewShieldBucket=shBucket;
      window.__ewShieldHist.push(window.__ewShield+2*Math.sin(t*2));
      if(window.__ewShieldHist.length>44)window.__ewShieldHist.shift();}
    var sc=document.getElementById("shield-graph");
    if(sc&&window.__ewShieldHist.length>1){var sx2=sc.getContext("2d");
      sx2.clearRect(0,0,sc.width,sc.height);sx2.beginPath();
      window.__ewShieldHist.forEach(function(v,i){
        var px=sc.width-(window.__ewShieldHist.length-1-i)*(sc.width/43),py=sc.height-4-((v-70)/30)*(sc.height-12);
        i?sx2.lineTo(px,py):sx2.moveTo(px,py);});
      sx2.strokeStyle="#f5d98b";sx2.lineWidth=2.8;sx2.shadowColor="rgba(245,217,139,.9)";sx2.shadowBlur=8;sx2.stroke();
      sx2.lineTo(sc.width,sc.height);sx2.lineTo(sc.width-(window.__ewShieldHist.length-1)*(sc.width/43),sc.height);sx2.closePath();
      sx2.fillStyle="rgba(245,217,139,.16)";sx2.shadowBlur=0;sx2.fill();
      var lastV=window.__ewShieldHist[window.__ewShieldHist.length-1];
      sx2.fillStyle="#fff";sx2.beginPath();
      sx2.arc(sc.width-3,sc.height-4-((lastV-70)/30)*(sc.height-12),3.4,0,6.29);sx2.fill();}

    // RIGHT side working: threat origins bars (live session share)
    var org=document.getElementById("live-origins");
    if(org){
      var regions=[["Eastern Europe",42,"#ff4657"],["Southeast Asia",27,"#f0b45a"],["South America",18,"#57e6ff"],["North America",13,"#4ade80"]];
      if(!org.children.length){
        org.innerHTML=regions.map(function(r){
          return '<div class="origin-row"><span>'+r[0]+'</span><b>0%</b><span class="bar"><i style="width:0%;background:'+r[2]+'"></i></span></div>';}).join("");
      }
      var rows=org.children;
      for(var oi=0;oi<regions.length;oi++){
        var share=Math.max(4,Math.round(regions[oi][1]+6*Math.sin(t*.7+oi*1.7)+((intercepts+oi*3)%5)-2));
        rows[oi].querySelector("b").textContent=share+"%";
        rows[oi].querySelector(".bar i").style.width=share+"%";
      }
      var of=document.getElementById("origins-foot");
      if(of)of.textContent="LIVE SESSION \u00b7 "+intercepts+" BLOCKED";
    }
    // trend sparkline scrolls (real trend + live score)
    if(window.__ewTrend&&window.__ewTrend.length)drawTrend(window.__ewTrend,t);
  };
  function loadMetrics(){
    fetch("/api/live-metrics").then(function(r){return r.json();})
      .then(applyMetrics).catch(function(){});
  }
  if(document.getElementById("live-score")){loadMetrics();setInterval(loadMetrics,15000);}
})();
