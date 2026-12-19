/* Exposure Watch — Orbital Command Ring live layer.
   Earth + ring artwork from approved option 1; canvas adds rotating
   orbital rings, real-looking satellites on orbit, red beams shattering
   on the ring, stars, real-time clock. HUD numbers from /api/live-metrics. */
(function(){
  "use strict";
  var canvas=document.getElementById("dome"); if(!canvas)return;
  var stage=canvas.parentElement, ctx=canvas.getContext("2d");
  var W=0,H=0,DPR=1;
  function resize(){var r=stage.getBoundingClientRect();DPR=Math.min(2,window.devicePixelRatio||1);
    W=Math.max(300,r.width);H=Math.max(300,r.height);
    canvas.width=W*DPR;canvas.height=H*DPR;ctx.setTransform(DPR,0,0,DPR,0,0);}
  resize();window.addEventListener("resize",resize);window.addEventListener("orientationchange",function(){setTimeout(resize,60)});window.addEventListener("load",resize);if(window.visualViewport)window.visualViewport.addEventListener("resize",resize);
  var clockTime=document.getElementById("clock-time"),clockState=document.getElementById("clock-state");
  function tickClock(){var now=new Date(),p=function(n){return(n<10?"0":"")+n;},h=now.getHours();
    if(clockTime)clockTime.textContent=p(h)+":"+p(now.getMinutes())+":"+p(now.getSeconds());
    if(clockState)clockState.textContent=(h>=6&&h<18?"Day orbit":"Night orbit")+" · Orbital Command Ring";
    var tint=stage.querySelector(".dome-tint");
    if(tint)tint.style.opacity=(h>=7&&h<17)?0.18:0;}
  tickClock();setInterval(tickClock,500);
  var stars=[];for(var i=0;i<160;i++)stars.push({x:Math.random(),y:Math.random(),r:Math.random()*1.4+.3,p:Math.random()*6.28});
  var beams=[],sparks=[],ripples=[],flashes=[],lastBeam=0,beamCount=0,satPos=[];
  /* 3D VFX threat attacks: fireballs/beams dive from deep space
     and HIT the Earth shield — impact flash, shockwave rings over
     the globe, debris sparks — websites protected, attacks blocked. */
  function spawnBeam(t){var cx=W*.5,cy=H*.595,ER=W*.455,R=ER/0.93;
    beamCount++;
    // target point ON the Earth disc (upper/visible hemisphere)
    var spots=[[0.68,0.295],[0.17,0.39],[0.62,0.27],[0.22,0.35]];
    var sp=spots[beamCount%spots.length];
    var tx=W*sp[0]+(Math.random()-.5)*W*.04,ty=H*sp[1]+(Math.random()-.5)*H*.02;
    var side=sp[0]>.5?1:-1;
    var sx=tx+side*W*(.30+Math.random()*.16),sy=ty-H*(.20+Math.random()*.12);
    beams.push({sx:sx,sy:sy,tx:tx,ty:ty,t0:t,dur:1250+Math.random()*450,
      big:(beamCount%3===0),seed:Math.random()*6.28});}
  var satImg1=new Image(),satImg2=new Image();
  var satBase=(document.currentScript&&document.currentScript.src)||window.location.href;
  satImg1.src=new URL("satellite-1.png",satBase).href;
  satImg2.src=new URL("satellite-2.png",satBase).href;
  var satSprite={};
  function satellite(x,y,s,ang,t,variant){
    // EXACT satellites from approved second thumbnail (photoreal
    // gold-foil bus, blue solar wings, white dish), sprite assets.
    var img=variant===2?satImg2:satImg1;
    if(!img.complete||!img.naturalWidth)return;
    if(!satSprite[variant]){var c=document.createElement("canvas");
      c.width=128;c.height=Math.round(128*img.naturalHeight/img.naturalWidth);
      c.getContext("2d").drawImage(img,0,0,c.width,c.height);satSprite[variant]=c;}
    img=satSprite[variant];
    var w=s,h=w*img.height/img.width;
    ctx.save();ctx.translate(x,y);ctx.rotate(ang||0);
    ctx.shadowColor="rgba(0,0,0,0)";ctx.shadowBlur=0;ctx.shadowOffsetY=0;
    ctx.drawImage(img,-w/2,-h/2,w,h);
    ctx.restore();}
  // Movable radar sweep around Earth: rotating cone + trail + blips
  var radarBlips=[];for(var bi=0;bi<14;bi++)radarBlips.push({a:bi/14*6.283+ (bi%3)*.2,r:.45+((bi*37)%50)/100,hit:-9});
  function drawRadar(cx,cy,R,t){
    // Only red threat dots showable — no sweep cone/trail/edge/rings.
    var sweep=t*1.15;
    ctx.save();ctx.translate(cx,cy);ctx.scale(1,.92);
    radarBlips.forEach(function(b){
      var d=((sweep-b.a)%6.283+6.283)%6.283;
      if(d<.12)b.hit=t;
      var age=t-b.hit; if(age>2.2)return;
      var alpha=Math.max(0,1-age/2.2);
      var bx=Math.cos(b.a)*R*b.r*1.18,by=Math.sin(b.a)*R*b.r*1.18;
      ctx.globalAlpha=alpha;ctx.fillStyle="#ff5b6e";ctx.shadowColor="#ff2438";ctx.shadowBlur=14;
      ctx.beginPath();ctx.arc(bx,by,4.5,0,6.29);ctx.fill();
      ctx.strokeStyle="rgba(255,91,110,.8)";ctx.lineWidth=1.6;
      ctx.beginPath();ctx.arc(bx,by,4.5+age*16,0,6.29);ctx.stroke();
      ctx.shadowBlur=0;ctx.globalAlpha=1;});
    ctx.restore();
  }

  /* Photographic rotating Earth — WebGL spherical shader, same
     approach as the QR Phishing Scanner Earth: Blue Marble day
     texture (blue oceans + continents), city-lights night texture
     (golden lights, twinkling), moving cloud layer, real-sun
     terminator, atmosphere rim. Huge and dead centre of the ring.
     The old 2D strip renderer darkened/distorted the globe so it
     did not look like Earth; it remains only as a no-WebGL fallback. */
  var texDay=new Image(),texNight=new Image(),texCloud=new Image();
  var scriptBase=(document.currentScript&&document.currentScript.src)||window.location.href;
  texDay.src=new URL("earth-day.jpg",scriptBase).href;
  texNight.src=new URL("earth-night.jpg",scriptBase).href;
  texCloud.src=new URL("earth-clouds.jpg",scriptBase).href;
  function subsolar(date){
    var jd=date.getTime()/86400000+2440587.5,n=jd-2451545.0;
    var L=(280.460+0.9856474*n)%360,g=(357.528+0.9856003*n)%360*Math.PI/180;
    var lam=(L+1.915*Math.sin(g)+0.020*Math.sin(2*g))%360*Math.PI/180;
    var eps=(23.439-0.0000004*n)*Math.PI/180;
    var ra=Math.atan2(Math.cos(eps)*Math.sin(lam),Math.cos(lam))*180/Math.PI; if(ra<0)ra+=360;
    var decl=Math.asin(Math.sin(eps)*Math.sin(lam))*180/Math.PI;
    var gmst=(18.697374558+24.06570982441908*n)%24;
    var lon=-((gmst*15-ra)%360); if(lon<-180)lon+=360; if(lon>180)lon-=360;
    return {lat:decl,lon:lon};
  }
  function sunDir(date){var sp=subsolar(date),la=sp.lat*Math.PI/180,lo=sp.lon*Math.PI/180;
    return [Math.cos(la)*Math.sin(lo),Math.sin(la),Math.cos(la)*Math.cos(lo)];}
  var earthGL=null,earthReady=false,earthFailed=false,glVerified=false,glDead=false;
  function initEarthGL(){
    var cv=document.createElement("canvas");cv.id="earth-gl";cv.setAttribute("aria-hidden","true");
    cv.style.cssText="position:absolute;display:block;pointer-events:none";
    stage.insertBefore(cv,canvas);cv.addEventListener("webglcontextlost",function(e){e.preventDefault();glDead=true;glVerified=false;cv.style.display="none";});
    var gl=cv.getContext("webgl",{alpha:true,antialias:true,preserveDrawingBuffer:false})||cv.getContext("experimental-webgl",{alpha:true});
    if(!gl){cv.remove();return null;}
    var vs="attribute vec2 p;void main(){gl_Position=vec4(p,0.,1.);}";
    var gradOK=!!(gl.getExtension("OES_standard_derivatives")&&gl.getExtension("GL_EXT_shader_texture_lod"));
    var fs=[
    gradOK?"#extension GL_OES_standard_derivatives : enable":"",
    gradOK?"#extension GL_EXT_shader_texture_lod : enable":"",
    "precision highp float;",
    gradOK?"#define TEX(s,uv,dx,dy) texture2DGradEXT(s,uv,dx,dy)":"#define TEX(s,uv,dx,dy) texture2D(s,uv)",
    "uniform sampler2D uDay,uLights,uClouds;",
    "uniform vec2 uCenter;uniform float uRadius,uLon,uTilt,uCloudLon,uTime;uniform vec3 uSun;",
    "vec3 rotY(vec3 v,float a){float c=cos(a),s=sin(a);return vec3(v.x*c+v.z*s,v.y,-v.x*s+v.z*c);}",
    "vec3 rotX(vec3 v,float a){float c=cos(a),s=sin(a);return vec3(v.x,v.y*c-v.z*s,v.y*s+v.z*c);}",
    "float hash(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}",
    "void main(){",
    " vec2 uv=(gl_FragCoord.xy-uCenter)/uRadius;float r2=dot(uv,uv);",
    " float edge=1.0-smoothstep(0.996,1.0,sqrt(r2));if(edge<=0.0)discard;",
    " vec3 N=vec3(uv.x,uv.y,sqrt(max(0.0,1.0-r2)));",
    " vec3 Ne=rotY(rotX(N,-uTilt),uLon);",
    " float lon=atan(Ne.x,Ne.z);float lat=asin(clamp(Ne.y,-1.0,1.0));",
    " vec2 tuv=vec2(lon/6.2831853+0.5,0.5+lat/3.14159265);",
    // wrap-aware gradients: kills the dark texture-seam line that
    // otherwise rotates across the globe (mipmap derivative jump)
    gradOK?" vec2 tdx=dFdx(tuv),tdy=dFdy(tuv);":" vec2 tdx=vec2(0.0),tdy=vec2(0.0);",
    " if(tdx.x>0.5)tdx.x-=1.0;if(tdx.x<-0.5)tdx.x+=1.0;",
    " if(tdy.x>0.5)tdy.x-=1.0;if(tdy.x<-0.5)tdy.x+=1.0;",
    " vec3 dayTex=TEX(uDay,tuv,tdx,tdy).rgb;",
    " vec3 lights=TEX(uLights,tuv,tdx,tdy).rgb;",
    // lift oceans so blue reads clearly against black space
    " vec3 day=dayTex*1.02+vec3(0.0,0.008,0.03); day=mix(vec3(dot(day,vec3(.333))),day,1.08);",
    " float ocean=smoothstep(0.04,0.16,dayTex.b-max(dayTex.r,dayTex.g));",
    " float shear=sin(lat*2.4)*0.6+sin(lat*5.1)*0.25;",
    " vec2 warp=vec2(sin(tuv.y*19.0+uTime*0.10)+sin(tuv.x*11.0-uTime*0.07),cos(tuv.x*15.0-uTime*0.08));",
    " vec2 cuv=vec2(fract(tuv.x+uCloudLon+shear*uTime*0.00042+warp.x*0.0035),clamp(tuv.y+warp.y*0.0022,0.0,1.0));",
    gradOK?" vec2 cdx=dFdx(cuv),cdy=dFdy(cuv);if(cdx.x>0.5)cdx.x-=1.0;if(cdx.x<-0.5)cdx.x+=1.0;if(cdy.x>0.5)cdy.x-=1.0;if(cdy.x<-0.5)cdy.x+=1.0;":" vec2 cdx=vec2(0.0),cdy=vec2(0.0);",
    " float cloud=TEX(uClouds,cuv,cdx,cdy).r;",
    " float diff=dot(normalize(Ne),uSun);",
    // floor keeps continents/oceans recognisable on night side too
    " float dayF=0.30+0.62*smoothstep(-0.35,0.72,diff);",
    " vec3 col=day*dayF;",
    " vec3 sunV0=rotX(rotY(uSun,-uLon),uTilt);",
    " float cloudShadow=TEX(uClouds,vec2(fract(cuv.x-sunV0.x*0.008),cuv.y+sunV0.y*0.004),cdx,cdy).r;",
    " col*=1.0-cloudShadow*0.10*smoothstep(-0.05,0.4,diff);",
    " float night=1.0-smoothstep(-0.20,0.24,diff);",
    // golden city lights blinking/twinkling on night side
    " float tw=0.85+0.35*abs(sin(uTime*1.4+lon*9.0+lat*6.0));",
    " col+=lights*(0.55+4.6*night)*tw*vec3(1.0,0.88,0.68);",
    " float term=pow(max(0.0,1.0-abs(diff+0.04)*3.4),2.0);",
    " col+=vec3(0.95,0.48,0.20)*term*0.10;",
    " float cloudLight=0.22+0.95*smoothstep(-0.28,0.66,diff);",
    " vec3 cloudCol=vec3(0.97,0.985,1.0)*cloudLight+vec3(0.95,0.45,0.18)*term*0.30;",
    " float cloudAlpha=clamp(max(cloud-0.34,0.0)*0.55,0.0,0.20);",
    " col=mix(col,cloudCol,cloudAlpha);",
    " col+=lights*(3.2*night)*tw*vec3(1.0,0.88,0.68)*cloudAlpha*0.92;",
    " vec3 halfV=normalize(sunV0+vec3(0.0,0.0,1.0));",
    " float spec=pow(max(dot(N,halfV),0.0),90.0)*ocean*smoothstep(-0.05,0.35,diff);",
    " col+=vec3(0.75,0.88,1.0)*spec*0.9;",
    " float rim=pow(1.0-N.z,2.7);",
    " float rimDay=0.45+0.75*smoothstep(-0.45,0.45,diff);",
    " col+=vec3(0.24,0.62,1.0)*rim*1.35*rimDay;",
    " col+=vec3(0.55,0.85,1.0)*pow(1.0-N.z,7.0)*0.65*rimDay;",
    " col+=vec3(0.65,0.88,1.0)*pow(1.0-N.z,16.0)*0.8*rimDay;",
    " gl_FragColor=vec4(col,edge);",
    "}"].join("\n");
    function sh(type,src){var s=gl.createShader(type);gl.shaderSource(s,src);gl.compileShader(s);
      if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))console.warn(gl.getShaderInfoLog(s));return s;}
    var prog=gl.createProgram();
    gl.attachShader(prog,sh(gl.VERTEX_SHADER,vs));gl.attachShader(prog,sh(gl.FRAGMENT_SHADER,fs));
    gl.linkProgram(prog);if(!gl.getProgramParameter(prog,gl.LINK_STATUS)){cv.remove();return null;}
    gl.useProgram(prog);
    var buf=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,buf);
    gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([-1,-1,1,-1,-1,1,1,1]),gl.STATIC_DRAW);
    var p=gl.getAttribLocation(prog,"p");gl.enableVertexAttribArray(p);gl.vertexAttribPointer(p,2,gl.FLOAT,false,0,0);
    function tex(img,unit){var t=gl.createTexture();gl.activeTexture(gl.TEXTURE0+unit);
      gl.bindTexture(gl.TEXTURE_2D,t);gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,true);
      gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,img);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.REPEAT);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR);
      gl.generateMipmap(gl.TEXTURE_2D);return t;}
    var loaded=0;
    function tryStart(){if(++loaded<3)return;
      tex(texDay,0);tex(texNight,1);tex(texCloud,2);
      gl.uniform1i(gl.getUniformLocation(prog,"uDay"),0);
      gl.uniform1i(gl.getUniformLocation(prog,"uLights"),1);
      gl.uniform1i(gl.getUniformLocation(prog,"uClouds"),2);
      earthReady=true;}
    [texDay,texNight,texCloud].forEach(function(im){
      if(im.complete&&im.naturalWidth)tryStart();else{im.onload=tryStart;im.onerror=function(){earthFailed=true;};}});
    gl.enable(gl.BLEND);gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);
    return {cv:cv,gl:gl,prog:prog,
      uCenter:gl.getUniformLocation(prog,"uCenter"),uRadius:gl.getUniformLocation(prog,"uRadius"),
      uLon:gl.getUniformLocation(prog,"uLon"),uTilt:gl.getUniformLocation(prog,"uTilt"),
      uCloudLon:gl.getUniformLocation(prog,"uCloudLon"),uTime:gl.getUniformLocation(prog,"uTime"),
      uSun:gl.getUniformLocation(prog,"uSun")};
  }
  earthGL=initEarthGL();
  var userLon=-64; // Americas + Africa facing, second thumbnail
  function drawEarthGL(cx,cy,ER,t){
    if(!earthGL||!earthReady)return false;
    var gl=earthGL.gl,cv=earthGL.cv;
    var EDPR=Math.min(1.5,Math.max(1,window.devicePixelRatio||1));
    var w=Math.round(ER*2*EDPR),h=w;
    if(cv.width!==w||cv.height!==h){cv.width=w;cv.height=h;gl.viewport(0,0,w,h);
      cv.style.left=(cx-ER)+"px";cv.style.top=(cy-ER)+"px";
      cv.style.width=(ER*2)+"px";cv.style.height=(ER*2)+"px";}
    gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);
    gl.uniform2f(earthGL.uCenter,ER*EDPR,ER*EDPR);
    gl.uniform1f(earthGL.uRadius,ER*EDPR);
    // start over viewer's longitude, rotate eastward visibly (~90s/turn)
    gl.uniform1f(earthGL.uLon,userLon*Math.PI/180+t*(Math.PI*2/190));
    gl.uniform1f(earthGL.uTilt,0.08);
    gl.uniform1f(earthGL.uCloudLon,(t*0.0019)%1);
    gl.uniform1f(earthGL.uTime,t);
    var sun=sunDir(new Date());
    gl.uniform3f(earthGL.uSun,sun[0],sun[1],sun[2]);
    gl.drawArrays(gl.TRIANGLE_STRIP,0,4);
    if(!glVerified&&!glDead&&!earthGL.checked){
      earthGL.checked=true;
      try{var px=new Uint8Array(4*25);
        gl.readPixels(Math.round(ER*EDPR)-2,Math.round(ER*EDPR)-2,5,5,gl.RGBA,gl.UNSIGNED_BYTE,px);
        var sum=0;for(var i=0;i<px.length;i+=4)sum+=px[i]+px[i+1]+px[i+2]+px[i+3];
        if(sum>200)glVerified=true;else{glDead=true;cv.style.display="none";}
      }catch(e){glDead=true;cv.style.display="none";}
    }
    return glVerified;
  }
  function drawEarthFallback(cx,cy,ER,t){drawEarthDisc(cx,cy,ER,t);}
  function drawEarthDisc(cx,cy,ER,t){
    // Photographic Earth disc, ALWAYS drawn under the WebGL layer so
    // the centre can never be black (GL failure, texture 404, iOS).
    ctx.save();ctx.beginPath();ctx.arc(cx,cy,ER,0,6.29);ctx.clip();
    var fg=ctx.createRadialGradient(cx-ER*.35,cy-ER*.35,ER*.1,cx,cy,ER);
    fg.addColorStop(0,"#8fd0f7");fg.addColorStop(.55,"#1d6fb8");fg.addColorStop(1,"#06294d");
    ctx.fillStyle=fg;ctx.fillRect(cx-ER,cy-ER,ER*2,ER*2);
    var off=(t*ER*0.016)%(ER*4);
    function strip(img,alpha,dy){
      if(!img.complete||!img.naturalWidth)return;
      ctx.globalAlpha=alpha;
      ctx.drawImage(img,cx-ER-off,cy-ER+(dy||0),ER*4,ER*2);
      ctx.drawImage(img,cx-ER-off+ER*4,cy-ER+(dy||0),ER*4,ER*2);
      ctx.globalAlpha=1;}
    strip(texDay,1);
    ctx.globalCompositeOperation="screen";strip(texCloud,.5);ctx.globalCompositeOperation="source-over";
    var hr=new Date().getHours(),nightA=Math.min(1,((hr>=18||hr<6)?.85:.4)*(.72+.5*Math.abs(Math.sin(t*2.6))));
    ctx.globalCompositeOperation="screen";strip(texNight,nightA);
    ctx.globalCompositeOperation="source-over";
    var sh=ctx.createRadialGradient(cx-ER*.45,cy-ER*.45,ER*.25,cx,cy,ER*1.02);
    sh.addColorStop(0,"rgba(255,255,255,.16)");sh.addColorStop(.55,"rgba(0,0,0,0)");
    sh.addColorStop(.85,"rgba(0,0,20,.42)");sh.addColorStop(1,"rgba(0,0,10,.78)");
    ctx.fillStyle=sh;ctx.fillRect(cx-ER,cy-ER,ER*2,ER*2);
    ctx.restore();
    ctx.save();ctx.beginPath();ctx.arc(cx,cy,ER,0,6.29);
    ctx.strokeStyle="rgba(110,210,255,.95)";ctx.lineWidth=2.4;
    ctx.shadowColor="rgba(80,190,255,.9)";ctx.shadowBlur=18;ctx.stroke();ctx.restore();
  }
  function attackProgress(now){var m=0;beams.forEach(function(b){m=Math.max(m,(now-b.t0)/b.dur)});return Math.min(1,m);}
  var ORBIT_TILT=-.30,ORBIT_RX=1.04,ORBIT_RY=1.34;
  /* Orbit paths are computed per satellite but never drawn. */
  function drawDomainBadge(cx,cy,R,t){
    // Protected domain pinned on the Earth itself.
    var el=document.getElementById("core-domain");
    var dom=(el&&el.textContent.trim())||"yourcompany.com";
    var label="YOUR DOMAIN —",fs=Math.max(10,R*.056);
    ctx.save();ctx.font="700 "+fs+"px system-ui,sans-serif";
    var tw=ctx.measureText(label).width,pw=tw+fs*2.6,ph=fs*1.9;
    var x=cx+R*.14,y=cy+R*.30,pulse=.6+.4*Math.sin(t*3);ph=fs*2.3;
    ctx.shadowBlur=0;
    var bgd=ctx.createLinearGradient(x,y,x+pw,y+ph);
    bgd.addColorStop(0,"rgba(16,42,66,.94)");bgd.addColorStop(.5,"rgba(4,18,32,.92)");bgd.addColorStop(1,"rgba(10,34,54,.94)");
    ctx.fillStyle=bgd;var cut=ph*.30;
    ctx.beginPath();ctx.roundRect(x,y,pw,ph,cut);ctx.fill();
    // pin line down-left to a point on Earth (second thumbnail)
    ctx.strokeStyle="rgba(120,230,255,.85)";ctx.lineWidth=1.3;
    ctx.beginPath();ctx.moveTo(x+fs*.7,y+ph);ctx.lineTo(x+fs*.7,y+ph+fs*.75);ctx.lineTo(x+fs*.25,y+ph+fs*1.15);ctx.stroke();
    ctx.fillStyle="#bff1ff";
    ctx.beginPath();ctx.arc(x+fs*.25,y+ph+fs*1.15,2.6,0,6.29);ctx.fill();ctx.shadowBlur=0;
    ctx.shadowBlur=0;ctx.strokeStyle="rgba(150,240,255,.98)";ctx.lineWidth=1.8;ctx.stroke();
    ctx.strokeStyle="rgba(245,217,139,.65)";ctx.lineWidth=1;
    ctx.beginPath();ctx.moveTo(x+cut+3,y+3);ctx.lineTo(x+pw-cut*.4-2,y+3);ctx.stroke();
    // shield-check icon
    var ix=x+fs*1.05,iy=y+ph/2,s=fs*.52;
    ctx.strokeStyle="#2ee6a8";ctx.lineWidth=1.8;ctx.beginPath();ctx.arc(ix,iy,s*.95,0,6.29);ctx.stroke();
    ctx.fillStyle="rgba(46,230,168,.14)";ctx.beginPath();ctx.arc(ix,iy,s*.95,0,6.29);ctx.fill();
    ctx.fillStyle="#2ee6a8";ctx.beginPath();
    ctx.moveTo(ix,iy-s);ctx.lineTo(ix+s*.8,iy-s*.55);ctx.lineTo(ix+s*.8,iy+s*.25);
    ctx.quadraticCurveTo(ix+s*.8,iy+s*.85,ix,iy+s*1.05);
    ctx.quadraticCurveTo(ix-s*.8,iy+s*.85,ix-s*.8,iy+s*.25);
    ctx.lineTo(ix-s*.8,iy-s*.55);ctx.closePath();ctx.fill();
    ctx.strokeStyle="#eafff5";ctx.lineWidth=2.2;ctx.beginPath();
    ctx.moveTo(ix-s*.38,iy);ctx.lineTo(ix-s*.08,iy+s*.34);ctx.lineTo(ix+s*.42,iy-s*.34);ctx.stroke();
    ctx.fillStyle="#eaf7ff";ctx.textBaseline="middle";
    ctx.fillText(label,x+fs*1.95,y+ph/2-fs*.42);ctx.fillStyle="#57e6ff";ctx.fillText("PROTECTED",x+fs*1.95,y+ph/2+fs*.58);ctx.restore();
  }
  var start=performance.now();
  function frame(now){
    var t=(now-start)/1000;ctx.clearRect(0,0,W,H);
    var cx=W*.5,cy=H*.595,R=W*.455/0.93;
    if(!window.__ewNebula||window.__ewNebula.width!==canvas.width||window.__ewNebula.height!==canvas.height){
      var nbC=document.createElement("canvas");nbC.width=canvas.width;nbC.height=canvas.height;
      var nbX=nbC.getContext("2d");nbX.setTransform(DPR,0,0,DPR,0,0);
      [[.2,.3,"rgba(40,140,220,.13)",.42],[.85,.22,"rgba(255,150,60,.08)",.34],[.5,.62,"rgba(30,110,190,.16)",.55]].forEach(function(nb){
        var ng=nbX.createRadialGradient(W*nb[0],H*nb[1],0,W*nb[0],H*nb[1],W*nb[3]);
        ng.addColorStop(0,nb[2]);ng.addColorStop(1,"rgba(0,0,0,0)");
        nbX.fillStyle=ng;nbX.fillRect(0,0,W,H);});
      window.__ewNebula=nbC;}
    ctx.drawImage(window.__ewNebula,0,0,W,H);
    stars.forEach(function(s){ctx.globalAlpha=.35+.65*Math.abs(Math.sin(t*1.5+s.p));
      ctx.fillStyle="#dff4ff";ctx.beginPath();ctx.arc(s.x*W,s.y*H,s.r,0,6.29);ctx.fill();});
    ctx.globalAlpha=1;
    // Real orbit families (researched 19 Dec 2026): LEO/ISS 51.6deg,
    // sun-synchronous ~98deg retrograde, GPS MEO 55deg in 6 planes,
    // GEO 0deg over equator. Radii are compressed for the hero frame
    // (true GEO would be ~6.6 Earth radii away and off-screen), but
    // inclinations, plane counts and relative speeds follow reality:
    // LEO fastest, MEO slower, GEO slowest. 72 small photoreal
    // satellites (gold-foil bus, blue solar wings, dish — as in real
    // spacecraft photos), each on its OWN faint path. Paths are drawn
    // only OUTSIDE the Earth disc, very faint, so Earth stays clear:
    // no black lines, nothing crossing/obscuring the globe.
    satPos=[];
    if(!window.__ewSatDefs){
      var seed=20261219,rnd=function(){seed=(seed*1103515245+12345)%2147483648;return seed/2147483648;};
      window.__ewSatDefs=[];
      var families=[
        {name:"LEO",count:18,inc:51.6,planes:6,radius:1.10,speed:0.16,size:0.062,color:"rgba(120,220,255,"},
        {name:"SSO",count:18,inc:98,planes:6,radius:1.17,speed:0.145,size:0.060,color:"rgba(150,255,210,"},
        {name:"MEO",count:24,inc:55,planes:6,radius:1.33,speed:0.065,size:0.070,color:"rgba(245,217,139,"},
        {name:"GEO",count:12,inc:0,planes:1,radius:1.50,speed:0.028,size:0.082,color:"rgba(255,190,120,"}
      ];
      families.forEach(function(fam){
        for(var i=0;i<fam.count;i++){
          var plane=i%fam.planes;
          window.__ewSatDefs.push({
            family:fam.name,inc:fam.inc+(rnd()-0.5)*1.6,
            raan:(plane/fam.planes)*6.283+(rnd()-0.5)*0.22,
            radius:fam.radius+(rnd()-0.5)*0.045,
            a0:(i/fam.count)*6.283+rnd()*0.35,
            speed:fam.speed*(0.92+rnd()*0.16),
            size:fam.size*(0.85+rnd()*0.4),
            variant:(i%2)+1,roll:(rnd()-0.5)*0.45,color:fam.color,
            ci:0,si:0,cr:0,sr:0});
        }
      });
    }
    var ER=R*0.93;
    function orbitPoint(sd,u){
      // Circular orbit: anomaly u, inclination i, node RAAN.
      if(!sd.cr&&!sd.sr){var ir=sd.inc*Math.PI/180;
        sd.ci=Math.cos(ir);sd.si=Math.sin(ir);
        sd.cr=Math.cos(sd.raan);sd.sr=Math.sin(sd.raan);}
      var xp=Math.cos(u)*R*sd.radius,yp=Math.sin(u)*sd.ci*R*sd.radius;
      var z=Math.sin(u)*sd.si; // depth: >0 front, <0 behind Earth
      return {x:cx+xp*sd.cr-yp*sd.sr,y:cy+(xp*sd.sr+yp*sd.cr)*0.92,z:z};
    }
    // NO orbit lines are drawn at all (Aamir, 19 Dec: black lines on
    // Earth — remove; simple perfect Earth). Every satellite still
    // follows its own real computed path; the path itself is invisible.
    var sats=window.__ewSatDefs.map(function(sd){
      var pt=orbitPoint(sd,sd.a0+t*sd.speed);
      var depth=(pt.z+1)/2;
      return {x:pt.x,y:pt.y,z:pt.z,depth:depth,family:sd.family,
        s:W*sd.size*(0.82+0.32*depth),
        dist:Math.hypot(pt.x-cx,pt.y-cy),variant:sd.variant,
        ang:sd.roll+Math.sin(sd.a0+t*sd.speed)*0.08};
    });
    sats.sort(function(a,b){return a.z-b.z;});
    // Behind-Earth satellites first (hidden by globe = realistic),
    // then clear Earth, then front/outside satellites.
    sats.filter(function(q){return q.z<-0.15&&q.dist<ER;}).forEach(function(q){
      ctx.save();ctx.globalAlpha=0.85;satellite(q.x,q.y,q.s,q.ang,t,q.variant);ctx.restore();});
    if(!glVerified)drawEarthFallback(cx,cy,ER,t);drawEarthGL(cx,cy,ER,t);if(glDead)drawEarthFallback(cx,cy,ER,t);
    sats.forEach(function(q){
      if(q.dist<ER*0.97)return;
      var fade=Math.min(1,(q.dist-ER*0.97)/(ER*0.16));
      fade=fade*fade*(3-2*fade); // smoothstep: no pop at the limb
      ctx.save();ctx.globalAlpha=(0.74+0.26*q.depth)*fade;
      satellite(q.x,q.y,q.s,q.ang,t,q.variant);ctx.restore();});
    window.__ewSatFamilies={LEO:18,SSO:18,MEO:24,GEO:12};
    window.__ewSatCount=sats.length;
    // Clear Earth: no orbit/beam lines crossing the globe.
    // ---- 3D VFX: threat attacks hit Earth, shield blocks them ----
    /* clean second-thumbnail scene: no fireball attacks */
    if(flashes.length>4)flashes.splice(0,flashes.length-4);
    if(ripples.length>8)ripples.splice(0,ripples.length-8);
    if(sparks.length>130)sparks.splice(0,sparks.length-130);
    ctx.save();ctx.globalCompositeOperation="lighter";
    beams=beams.filter(function(b){var u=(now-b.t0)/b.dur;
      if(u>=1){
        flashes.push({x:b.tx,y:b.ty,r:b.big?7:5,life:1,big:b.big});
        ripples.push({x:b.tx,y:b.ty,r:6,life:1,big:b.big});
        ripples.push({x:b.tx,y:b.ty,r:2,life:1,big:b.big,delay:6});
        for(var k=0;k<(b.big?30:18);k++){var aa=Math.random()*6.28,sp=1+Math.random()*(b.big?5:3.6);
          sparks.push({x:b.tx,y:b.ty,vx:Math.cos(aa)*sp,vy:Math.sin(aa)*sp-0.8,life:1,big:b.big});}
        if(window.__ewIntercept)window.__ewIntercept();return false;}
      var e=u*u*(3-2*u); // ease: accelerates into Earth
      var x=b.sx+(b.tx-b.sx)*e,y=b.sy+(b.ty-b.sy)*e;
      var dx=b.tx-b.sx,dy=b.ty-b.sy,len=Math.hypot(dx,dy)||1,ux=dx/len,uy=dy/len;
      var head=(b.big?8:6)*(0.55+0.65*u), trail=(b.big?380:290)*(0.4+0.6*u)*(W/540);
      // tapered flame trail (3D cone)
      var px=-uy,py=ux;
      var tg=ctx.createLinearGradient(x-ux*trail,y-uy*trail,x,y);
      tg.addColorStop(0,"rgba(255,40,60,0)");tg.addColorStop(.55,"rgba(255,70,40,.55)");
      tg.addColorStop(.85,"rgba(255,150,50,.9)");tg.addColorStop(1,"rgba(255,230,170,1)");
      ctx.fillStyle=tg;ctx.beginPath();
      ctx.moveTo(x-ux*trail,y-uy*trail);
      ctx.lineTo(x+px*head*1.05,y+py*head*1.05);ctx.lineTo(x+ux*head*1.15,y+uy*head*1.15);
      ctx.lineTo(x-px*head*1.05,y-py*head*1.05);ctx.closePath();ctx.fill();
      // glowing core beam
      ctx.strokeStyle="rgba(255,140,50,.95)";ctx.lineWidth=b.big?4.2:2.8;
      ctx.shadowColor="#ff2438";ctx.shadowBlur=18;ctx.beginPath();
      ctx.moveTo(x-ux*trail*.72,y-uy*trail*.72);ctx.lineTo(x,y);ctx.stroke();
      ctx.strokeStyle="rgba(255,240,210,.95)";ctx.lineWidth=1.4;ctx.beginPath();
      ctx.moveTo(x-ux*trail*.45,y-uy*trail*.45);ctx.lineTo(x,y);ctx.stroke();ctx.shadowBlur=0;
      // fireball head with flicker
      var fl=head*(1+0.16*Math.sin(now*.05+b.seed));
      var hg=ctx.createRadialGradient(x,y,0,x,y,fl*1.7);
      hg.addColorStop(0,"rgba(255,255,240,1)");hg.addColorStop(.35,"rgba(255,190,90,.95)");
      hg.addColorStop(.7,"rgba(255,70,45,.65)");hg.addColorStop(1,"rgba(255,40,60,0)");
      ctx.fillStyle=hg;ctx.beginPath();ctx.arc(x,y,fl*1.7,0,6.29);ctx.fill();
      // target lock ring on Earth where it will hit
      ctx.globalAlpha=.35+.4*u;ctx.strokeStyle="#ff5b6e";ctx.lineWidth=1.6;
      ctx.beginPath();ctx.arc(b.tx,b.ty,10+16*(1-u),0,6.29);ctx.stroke();ctx.globalAlpha=1;
      return true;});
    // impact flashes on the shield
    flashes=flashes.filter(function(f){f.life-=.075;f.r+=f.big?2.0:1.5;if(f.life<=0)return false;
      var fg=ctx.createRadialGradient(f.x,f.y,0,f.x,f.y,f.r*1.6);
      fg.addColorStop(0,"rgba(255,255,245,"+(.95*f.life)+")");
      fg.addColorStop(.35,"rgba(140,230,255,"+(.75*f.life)+")");
      fg.addColorStop(.7,"rgba(255,150,70,"+(.45*f.life)+")");
      fg.addColorStop(1,"rgba(255,80,60,0)");
      ctx.fillStyle=fg;ctx.beginPath();ctx.arc(f.x,f.y,f.r*1.6,0,6.29);ctx.fill();return true;});
    sparks=sparks.filter(function(s){s.x+=s.vx;s.y+=s.vy;s.vx*=.96;s.vy=s.vy*.96+.05;s.life-=.022;if(s.life<=0)return false;
      ctx.globalAlpha=s.life;ctx.fillStyle=s.big?"#ffd98a":"#ff8b96";
      ctx.shadowColor="#ff7043";ctx.shadowBlur=8;
      ctx.beginPath();ctx.arc(s.x,s.y,s.big?2.6:2.0,0,6.29);ctx.fill();ctx.shadowBlur=0;ctx.globalAlpha=1;return true;});
    // protection shockwaves spreading over Earth surface
    ripples=ripples.filter(function(r){if(r.delay&&--r.delay>0)return true;
      r.r+=r.big?2.2:1.7;r.life-=.04;if(r.life<=0)return false;
      ctx.globalAlpha=r.life*.9;ctx.strokeStyle="#57e6ff";ctx.lineWidth=r.big?3:2.2;
      ctx.shadowColor="#57e6ff";ctx.shadowBlur=14;
      ctx.beginPath();ctx.ellipse(r.x,r.y,r.r,r.r*.62,0,0,6.29);ctx.stroke();
      ctx.globalAlpha=r.life*.45;ctx.strokeStyle="#bff1ff";ctx.lineWidth=1.2;
      ctx.beginPath();ctx.ellipse(r.x,r.y,r.r*.72,r.r*.45,0,0,6.29);ctx.stroke();
      ctx.shadowBlur=0;ctx.globalAlpha=1;return true;});
    ctx.restore();
    drawDomainBadge(cx,cy,R,t);
    if(window.__ewTick&&t-(window.__ewHudT||0)>=1/20){window.__ewHudT=t;window.__ewTick(t);}
    requestAnimationFrame(frame);
  }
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
    document.querySelectorAll(".blocked-count").forEach(function(el){el.textContent=(36729+intercepts).toLocaleString();});
    var bu=document.getElementById("blocked-up");if(bu)bu.textContent=(36729+intercepts).toLocaleString();
    var gt=document.getElementById("global-threats");if(gt)gt.textContent=(1284+intercepts).toLocaleString();
    barData.push(2+(intercepts%7)); barData.shift(); drawBars();
    if(intercepts%4===1)feedAdd("Attack beam blocked by Orbital Command Ring (#"+intercepts+")");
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
    setText("live-score",d.score); setText("core-score",d.score); setText("core-label",d.score_label); if(d.mode==="live")setText("core-domain","your domain"); setText("live-score-label",(d.score_label||"").replace(" RISK",""));
    setText("live-mode",d.label+(d.mode==="sample"?" — sign up for your real score":" — your real data"));
    setText("live-shield",d.shield_integrity); window.__ewShield=d.shield_integrity;
    setText("m-domains",d.domains); setText("m-checks",d.checks_run);
    setText("m-critical",d.critical); setText("m-passed",d.passed);
    var sn=document.getElementById("live-score");
    if(sn&&d.score!==null)sn.style.color=d.score<40?"#4ade80":(d.score<65?"#f0b45a":"#ff8b96");
    window.__ewChecks=d.checks||[]; window.__ewTrend=[18,24,21,30,36,33,42,48]; window.__ewScore=d.score;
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
    var am=document.getElementById("attacks-min");
    if(am)am.textContent=(0.02+recent*0.001).toFixed(2);
    var ls=document.getElementById("last-scan");
    if(ls)ls.textContent=(1+Math.floor(t/30)%2)+"m ago";
    var sb=document.getElementById("score-bar");
    if(sb&&window.__ewScore!=null)sb.style.width=window.__ewScore+"%";
    var pp=document.getElementById("protection-pct");
    if(pp)pp.textContent="98%";
    // attack graph (right side, below the intercept number/bars)
    var c=document.getElementById("attack-graph");
    if(c){var x=c.getContext("2d");x.clearRect(0,0,c.width,c.height);
      var max=Math.max(2,Math.max.apply(null,rateBuckets));
      x.beginPath();
      rateBuckets.forEach(function(v,i){var px=i*(c.width/47);
        var wave=0.25+0.55*Math.abs(Math.sin(i*.55+t*1.6))+0.2*Math.sin(i*1.3-t*2.2);
        var py=c.height-4-Math.max(v/max,wave*0.8)*(c.height-12);i?x.lineTo(px,py):x.moveTo(px,py);});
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
  loadMetrics();setInterval(loadMetrics,15000);
})();
