/* Exposure Watch static app: honest client-side account + real DNS checks.
   GitHub Pages has no server, so accounts/domains/history live only in this
   browser (localStorage). Passwords are stored as SHA-256 hashes, never plain.
   Scans query public DNS-over-HTTPS; SSL uses crt.sh, honest "unknown" on failure. */
(function(){
"use strict";
const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)];
const LS={users:"ew_users_v1",session:"ew_session_v1",data:"ew_data_v1"};
const load=(k,d)=>{try{return JSON.parse(localStorage.getItem(k))??d}catch(e){return d}};
const save=(k,v)=>localStorage.setItem(k,JSON.stringify(v));
let mode="login";
async function hash(pw,salt){
  const s=salt+":"+pw;
  if(crypto?.subtle){const b=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(s));
    return [...new Uint8Array(b)].map(x=>x.toString(16).padStart(2,"0")).join("")}
  let h=5381;for(const c of s)h=((h<<5)+h+c.charCodeAt(0))>>>0;return "f"+h.toString(16)}
const user=()=>{const e=load(LS.session,null);return e?load(LS.users,{})[e]?e:null:null};
const data=()=>load(LS.data,{});
function toast(msg){const t=$("#ew-toast");t.textContent=msg;t.hidden=false;
  clearTimeout(t._h);t._h=setTimeout(()=>t.hidden=true,6000)}
function openAuth(m){mode=m;$("#ew-auth").hidden=false;renderAuth();
  setTimeout(()=>$("#ew-email").focus(),50)}
function closeAuth(){$("#ew-auth").hidden=true}
function renderAuth(){
  $("#ew-auth-title").textContent=mode==="login"?"Log in to Exposure Watch":"Create your free account";
  $("#ew-auth-submit").textContent=mode==="login"?"LOG IN":"CREATE ACCOUNT";
  $("#ew-auth-switch").textContent=mode==="login"?"New here? Create a free account":"Already have an account? Log in";
  $("#ew-auth-error").textContent="";$("#ew-auth-reset").hidden=true}
async function submitAuth(ev){ev.preventDefault();
  const email=$("#ew-email").value.trim().toLowerCase(),pw=$("#ew-password").value;
  const err=$("#ew-auth-error"),users=load(LS.users,{});
  if(!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)){err.textContent="Enter a valid email address.";return}
  if(pw.length<8){err.textContent="Password must be at least 8 characters.";return}
  if(mode==="signup"){
    if(users[email]){err.textContent="Account already exists — log in instead.";return}
    const salt=Math.random().toString(36).slice(2,12);
    users[email]={salt,hash:await hash(pw,salt),created:Date.now()};save(LS.users,users);
  }else{
    const u=users[email];
    if(!u){err.textContent="No account for this email on this device — create a free account first.";return}
    if(await hash(pw,u.salt)!==u.hash){err.textContent="Wrong password. Forgot it? Use the reset link below — this account lives only in this browser.";$("#ew-auth-reset").hidden=false;return}
  }
  save(LS.session,email);closeAuth();renderSession();
  toast("Welcome, "+email+". Add your domain below and run a free scan.");
  $("#ew-dashboard").scrollIntoView({behavior:"smooth"})}
function logout(){localStorage.removeItem(LS.session);renderSession();toast("Logged out.")}
function myData(){const d=data(),e=user();if(!e)return{domains:[],history:[]};
  d[e]=d[e]||{domains:[],history:[]};return d[e]}
function putData(v){const d=data();d[user()]=v;save(LS.data,d)}
function renderSession(){
  const e=user();
  $("#ew-nav-auth").innerHTML=e?
    `<span class="ew-user">${e.replace(/[<>&"]/g,c=>({"<":"&lt;",">":"&gt;","&":"&amp;",'"':"&quot;"}[c]))}</span> <a href="#ew-dashboard">Dashboard</a> <a href="#" id="ew-logout">Log out</a>`:
    `<a href="#" data-auth="login">Log in</a> <a class="nav-cta" href="#" data-auth="signup">Get started</a>`;
  $("#ew-dashboard").hidden=!e;
  if(e){$("#ew-dash-user").textContent=e;renderDomains()}
  bind()}
function renderDomains(){
  const d=myData(),box=$("#ew-domains");
  box.innerHTML=d.domains.length?"":"<p class='ew-muted'>No domain yet. Free plan: 1 domain, manual scans.</p>";
  d.domains.forEach(dom=>{
    const last=[...d.history].reverse().find(h=>h.domain===dom);
    const div=document.createElement("div");div.className="ew-domain";
    div.innerHTML=`<b>${dom}</b><span>${last?"Last scan: "+new Date(last.at).toLocaleString()+" — "+last.summary:"Not scanned yet"}</span>
      <button class="btn primary small" data-scan="${dom}">SCAN NOW</button>
      <button class="btn ghost small" data-del="${dom}">REMOVE</button>`;
    box.appendChild(div)});
  const h=$("#ew-history");
  h.innerHTML=d.history.length?[...d.history].reverse().slice(0,10).map(x=>
    `<li>${new Date(x.at).toLocaleString()} — <b>${x.domain}</b>: ${x.summary}</li>`).join("")
    :"<li class='ew-muted'>No scans yet.</li>";
  bind()}
async function doh(name,type){
  const r=await fetch(`https://cloudflare-dns.com/dns-query?name=${encodeURIComponent(name)}&type=${type}`,
    {headers:{accept:"application/dns-json"}});
  if(!r.ok)throw new Error("DNS "+r.status);
  const j=await r.json();return (j.Answer||[]).map(a=>a.data.replace(/^"|"$/g,""))}
async function sslCheck(dom){
  try{
    const ctl=new AbortController();setTimeout(()=>ctl.abort(),12000);
    const r=await fetch(`https://crt.sh/?q=${encodeURIComponent(dom)}&output=json`,{signal:ctl.signal});
    if(!r.ok)throw 0;const certs=await r.json();
    const now=Date.now();
    const valid=certs.filter(c=>Date.parse(c.not_before)<=now&&Date.parse(c.not_after)>now);
    const named=valid.filter(c=>String(c.name_value||c.common_name||"").toLowerCase().split(/\n/)
      .some(n=>n===dom||n==="*."+dom.split(".").slice(1).join(".")));
    const live=(named.length?named:valid).map(c=>Date.parse(c.not_after)).sort((a,b)=>b-a)[0];
    if(!live)return{status:"unknown",label:"SSL: could not verify a current certificate"};
    const days=Math.floor((live-now)/864e5);
    return days<30?{status:"warn",label:`SSL certificate expires in ${days} days`}
                  :{status:"ok",label:`SSL certificate valid (${days} days left)`};
  }catch(e){return{status:"unknown",label:"SSL: could not verify from browser"}}}
const cleanDomain=v=>v.trim().toLowerCase().replace(/^https?:\/\//,"").replace(/^[^/@]+@/,"").replace(/[\/:?#].*$/,"").replace(/\.$/,"").replace(/^www\./,"");
const validDomain=d=>/^(?=.{4,253}$)([a-z0-9-]+\.)+[a-z]{2,}$/.test(d);
function summaryFor(checks){
  const n=s=>checks.filter(c=>c.status===s).length,parts=[];
  if(n("risk"))parts.push(n("risk")+" at risk");
  if(n("warn"))parts.push(n("warn")+" warning");
  if(n("unknown"))parts.push(n("unknown")+" could not verify");
  return parts.length?parts.join(", "):"all checks OK"}
async function scan(dom){
  const out=$("#ew-result");out.hidden=false;
  out.innerHTML=`<h3>Scanning ${dom}…</h3><p class="ew-muted">Checking DMARC, SPF and SSL live…</p>`;
  out.scrollIntoView({behavior:"smooth"});
  let dmarc,spf;
  const sslP=sslCheck(dom);
  try{const t=await doh("_dmarc."+dom,"TXT");
    const rec=t.find(x=>x.toLowerCase().includes("v=dmarc1"));
    dmarc=!rec?{status:"risk",label:"Email impersonation: AT RISK — no DMARC record, criminals can spoof your email"}
      :/p=none/i.test(rec)?{status:"warn",label:"Email impersonation: DMARC found but policy is p=none (monitoring only)"}
      :{status:"ok",label:"Email impersonation: DMARC protection active ("+(rec.match(/p=(\w+)/i)||[])[1]+")"};
  }catch(e){dmarc={status:"unknown",label:"Email impersonation: could not check (DNS lookup failed)"}}
  try{const t=await doh(dom,"TXT");
    const rec=t.find(x=>x.toLowerCase().startsWith("v=spf1"));
    spf=!rec?{status:"risk",label:"SPF record: MISSING — anyone can send email as your domain"}
      :/[-~]all/i.test(rec)?{status:"ok",label:"SPF record: PASSED"}
      :{status:"warn",label:"SPF record: present but weak (no -all/~all)"};
  }catch(e){spf={status:"unknown",label:"SPF record: could not check (DNS lookup failed)"}}
  const ssl=await sslP;
  const checks=[dmarc,ssl,spf];
  const summary=summaryFor(checks);
  out.innerHTML=`<h3>Report for ${dom}</h3><p class="ew-muted">${new Date().toLocaleString()} — live DNS checks</p>`+
    checks.map(c=>`<p class="ew-check ${c.status}">${c.status==="ok"?"✓":c.status==="unknown"?"?":"⚠"} ${c.label}</p>`).join("")+
    `<button class="btn ghost small" id="ew-pdf">DOWNLOAD REPORT (.txt)</button>`;
  $("#ew-pdf").onclick=()=>downloadReport(dom,checks);
  if(user()){const d=myData();d.history.push({domain:dom,at:Date.now(),summary});putData(d);renderDomains()}
  return checks}
function downloadReport(dom,checks){
  const txt=`EXPOSURE WATCH REPORT\nDomain: ${dom}\nDate: ${new Date().toLocaleString()}\n\n`+
    checks.map(c=>"- "+c.label).join("\n")+"\n\nSee your risk before attackers do.";
  const a=document.createElement("a");
  a.href=URL.createObjectURL(new Blob([txt],{type:"text/plain"}));
  a.download="exposure-watch-"+dom+".txt";a.click();URL.revokeObjectURL(a.href)}
function addDomain(ev){ev.preventDefault();
  const dom=cleanDomain($("#ew-domain-input").value);
  if(!validDomain(dom)){toast("Enter a valid domain, e.g. yourcompany.com");return}
  const d=myData();
  if(d.domains.includes(dom)){toast(dom+" is already on your dashboard.");return}
  if(d.domains.length>=1){toast("Free plan allows 1 domain. Remove it first, or upgrade for more.");return}
  d.domains.push(dom);putData(d);$("#ew-domain-input").value="";renderDomains();scan(dom)}
function locked(feature){
  toast(feature+" is a paid Pro feature — it unlocks after payment. Free plan includes manual scans for 1 domain. Contact us to activate Pro.")}
function bind(){
  $$("[data-auth]").forEach(a=>a.onclick=e=>{e.preventDefault();openAuth(a.dataset.auth)});
  const lo=$("#ew-logout");if(lo)lo.onclick=e=>{e.preventDefault();logout()};
  $$("[data-scan]").forEach(b=>b.onclick=()=>scan(b.dataset.scan));
  $$("[data-del]").forEach(b=>b.onclick=()=>{const d=myData();
    d.domains=d.domains.filter(x=>x!==b.dataset.del);putData(d);renderDomains()});
  $$("[data-locked]").forEach(b=>b.onclick=e=>{e.preventDefault();locked(b.dataset.locked)});
  $$("[data-plan]").forEach(b=>{b.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();b.click()}};b.onclick=()=>{
    if(b.dataset.plan==="FREE"){user()?$("#ew-dashboard").scrollIntoView({behavior:"smooth"}):openAuth("signup")}
    else locked(b.dataset.plan+" plan")}})}
document.addEventListener("DOMContentLoaded",()=>{
  $("#ew-auth-form").addEventListener("submit",submitAuth);
  $("#ew-auth-reset").onclick=e=>{e.preventDefault();
    const email=$("#ew-email").value.trim().toLowerCase(),users=load(LS.users,{});
    if(!users[email]){$("#ew-auth-error").textContent="Enter the account email above first, then reset.";return}
    if(!confirm("Reset this account on this device? Its saved domain and history here will be removed."))return;
    delete users[email];save(LS.users,users);
    const d=data();delete d[email];save(LS.data,d);
    if(load(LS.session,null)===email)localStorage.removeItem(LS.session);
    mode="signup";renderAuth();renderSession();
    $("#ew-auth-error").textContent="Account reset on this device. Create it again with a new password."};
  $("#ew-auth-switch").onclick=e=>{e.preventDefault();mode=mode==="login"?"signup":"login";renderAuth()};
  $("#ew-auth-close").onclick=closeAuth;
  $("#ew-auth").addEventListener("click",e=>{if(e.target.id==="ew-auth")closeAuth()});
  document.addEventListener("keydown",e=>{if(e.key==="Escape")closeAuth()});
  $("#ew-add-form").addEventListener("submit",addDomain);
  $("#ew-quick-form").addEventListener("submit",e=>{e.preventDefault();
    const dom=cleanDomain($("#ew-quick-input").value);
    if(!validDomain(dom)){toast("Enter a valid domain, e.g. yourcompany.com");return}
    scan(dom)});
  renderSession();bind()});
window.__ew={scan,cleanDomain,validDomain,hash,summaryFor};
})();
