import base64
import hashlib
import secrets
import time
from typing import Literal

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from app import database
from app.config import settings


def _cipher() -> Fernet:
    if not settings.admin_secret_key:
        raise RuntimeError("ADMIN_SECRET_KEY is required to encrypt provider keys.")
    key = base64.urlsafe_b64encode(hashlib.sha256(
        ("open-search-pool-provider-keys:" + settings.admin_secret_key).encode()
    ).digest())
    return Fernet(key)


def encrypt_provider_key(value: str) -> str:
    return _cipher().encrypt(value.encode()).decode()


def decrypt_provider_key(value: str) -> str:
    try:
        return _cipher().decrypt(value.encode()).decode()
    except (InvalidToken, ValueError) as exc:
        raise RuntimeError("Could not decrypt provider key. Check ADMIN_SECRET_KEY.") from exc


def _authenticated(request: Request) -> None:
    if request.session.get("admin_authenticated") is not True:
        raise HTTPException(status_code=401, detail="Admin login required.")


LOGIN = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Open Search Pool</title><style>
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0b1020;color:#edf2fc;font:15px system-ui}.panel{width:min(420px,calc(100% - 32px));padding:38px;background:#151f33;border:1px solid #2b3954;border-radius:20px}h1{margin:0 0 8px}p{color:#98a7c2}label{display:block;margin:18px 0 7px;color:#b8c5dc}input{width:100%;padding:13px;border:1px solid #34425f;border-radius:10px;background:#0e1729;color:white}button{width:100%;margin-top:24px;padding:13px;border:0;border-radius:10px;background:#7182ff;color:white;font-weight:700}.error{color:#ff8f9c}</style><body><form class="panel" method="post" action="/login"><h1>Open Search Pool</h1><p>Admin Console · Sign in to continue</p>{error}<label>Username</label><input name="username" autocomplete="username" required><label>Password</label><input name="password" type="password" autocomplete="current-password" required><button>Sign in</button></form></body></html>"""

DASHBOARD = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Open Search Pool</title><style>
:root{--bg:#0b1020;--panel:#151f33;--line:#2a3954;--muted:#91a1bd;--text:#edf2fc;--blue:#7888ff;--green:#39c99a;--red:#ff7185}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px system-ui}.layout{display:flex;min-height:100vh}.side{width:220px;background:#0e1729;border-right:1px solid var(--line);padding:24px 15px}.brand{font-size:17px;font-weight:750;padding:0 10px 30px}.logo{display:inline-grid;place-items:center;background:#6576ee;border-radius:9px;width:32px;height:32px;margin-right:8px}.nav button{display:block;width:100%;padding:13px;text-align:left;border:0;border-radius:9px;background:none;color:#aab8ce;margin:3px 0;cursor:pointer}.nav button.active,.nav button:hover{background:#202d49;color:white}.main{flex:1;min-width:0;max-width:1500px;margin:auto;padding:28px 32px}.top{display:flex;justify-content:space-between;align-items:center;margin-bottom:24px}.top h1{margin:0;font-size:25px}.muted{color:var(--muted)}.btn{border:1px solid var(--line);border-radius:9px;padding:9px 13px;background:#1b2942;color:white;cursor:pointer}.primary{background:var(--blue);border-color:var(--blue)}.danger{color:#ff9aaa}.grid{display:grid;gap:15px}.stats{grid-template-columns:repeat(4,minmax(0,1fr));margin-bottom:15px}.two{grid-template-columns:1.5fr 1fr}.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:18px;min-width:0}.stat-label{color:#9aaac3;font-size:12px}.value{font-size:28px;font-weight:750;margin:13px 0 3px}.page{display:none}.page.active{display:block}.card h3{font-size:14px;margin:0 0 16px}.chart{height:230px;width:100%}table{border-collapse:collapse;width:100%;white-space:nowrap}th,td{text-align:left;padding:12px;border-bottom:1px solid #28364f;font-size:12px}th{color:#8293af;font-weight:600}.table{overflow:auto}.pill{border-radius:20px;padding:4px 8px;background:#26344d;color:#b8c7ed;font-size:10px}.ok{background:#143c37;color:#5fe0b4}.bad{background:#482532;color:#ff9cab}.field{margin:12px 0}.field label{display:block;color:#9eacc4;font-size:12px;margin-bottom:7px}.field input,.field select,.field textarea{width:100%;padding:11px;border:1px solid #34425d;border-radius:9px;background:#0e1729;color:white}.field textarea{min-height:100px}.formgrid{display:grid;grid-template-columns:1fr 1fr;gap:12px}.result{background:#0a1222;border:1px solid #2b3954;border-radius:9px;padding:14px;max-height:450px;overflow:auto;white-space:pre-wrap;font:12px/1.6 monospace}.toolbar{display:flex;gap:10px;margin-bottom:14px;flex-wrap:wrap}.toolbar select{background:#111b2e;color:white;padding:9px;border:1px solid var(--line);border-radius:8px}.notice{padding:12px;background:#1d2b46;color:#b8c6ed;border-radius:9px;margin:12px 0;font-size:12px}.barrow{display:flex;gap:12px;align-items:center;margin:17px 0}.barrow b{width:75px;text-transform:capitalize}.bar{height:8px;background:#293750;border-radius:20px;flex:1;overflow:hidden}.bar i{display:block;height:100%;background:linear-gradient(90deg,#7484ff,#43c5ae)}.empty{text-align:center;padding:24px;color:#8191ab}.modal{display:none;position:fixed;inset:0;background:#000b;place-items:center;padding:20px}.modal.open{display:grid}.modal form{width:min(480px,100%);background:var(--panel);padding:24px;border-radius:15px;border:1px solid var(--line)}@media(max-width:950px){.stats{grid-template-columns:repeat(2,1fr)}.two{grid-template-columns:1fr}}@media(max-width:650px){.side{width:62px;padding:15px 7px}.brand{font-size:0;padding:0 5px 20px}.nav button{text-align:center;font-size:0;padding:14px 3px}.nav button:before{content:attr(data-icon);font-size:17px}.main{padding:18px 12px}.formgrid{grid-template-columns:1fr}.stats{gap:8px}.value{font-size:22px}.card{padding:13px}}
</style></head><body><div class="layout"><aside class="side"><div class="brand"><span class="logo">OS</span>Open Search Pool</div><nav class="nav"><button class="active" data-icon="◫" onclick="go('overview',this)">◫　Overview</button><button data-icon="⌁" onclick="go('testing',this)">⌁　API Playground</button><button data-icon="◈" onclick="go('keys',this)">◈　Providers & Keys</button><button data-icon="▥" onclick="go('reports',this)">▥　Reports</button><button data-icon="≡" onclick="go('logs',this)">≡　Request Logs</button><button data-icon="♥" onclick="go('health',this)">♥　Provider Health</button><button data-icon="⚙" onclick="go('system',this)">⚙　System Status</button></nav></aside><main class="main"><header class="top"><div><div class="muted" style="font-size:11px;margin-bottom:5px">CONTROL CENTER</div><h1 id="title">Overview</h1><div class="muted" style="margin-top:6px">Monitor search service health and API usage</div></div><div style="display:flex;gap:8px"><button class="btn" onclick="refresh()">↻ Refresh</button><button class="btn" onclick="logout()">Sign out</button></div></header>
<section id="overview" class="page active"><div class="grid stats"><div class="card"><div class="stat-label">Total Requests</div><div class="value" id="total">—</div><div class="muted">Selected time range</div></div><div class="card"><div class="stat-label">Success Rate</div><div class="value" id="success">—</div><div class="muted">Successful / total requests</div></div><div class="card"><div class="stat-label">Average Latency</div><div class="value" id="latency">—</div><div class="muted">milliseconds</div></div><div class="card"><div class="stat-label">Available Provider Keys</div><div class="value" id="keys">—</div><div class="muted">Available / total</div></div></div><div class="grid two"><div class="card"><h3>Request Trend <select id="range" onchange="overview()" style="float:right;background:#111b2e;color:white;border:1px solid #34425d;padding:5px;border-radius:6px"><option value="24">24 hours</option><option value="168">7 days</option><option value="720">30 days</option></select></h3><canvas class="chart" id="trend"></canvas></div><div class="card"><h3>Provider Distribution</h3><div id="distribution"></div></div></div><div class="card" style="margin-top:15px"><h3>Provider Status</h3><div class="table"><table><thead><tr><th>PROVIDER</th><th>KEYS</th><th>Available</th><th>Requests</th><th>Errors</th><th>Success Rate</th></tr></thead><tbody id="provider-table"></tbody></table></div></div></section>
<section id="testing" class="page"><div class="grid two"><div class="card"><h3>Send Search Requests</h3><div class="field"><label>Search Query</label><textarea id="query" placeholder="e.g. latest open-source AI search engines"></textarea></div><div class="formgrid"><div class="field"><label>Provider</label><select id="provider"><option value="auto">Auto</option><option>ddgs</option><option>searxng</option><option>tavily</option><option>brave</option></select></div><div class="field"><label>Routing Strategy</label><select id="strategy"><option value="free_first">Free First</option><option value="paid_first">Paid First</option><option value="free_only">Free Only</option><option value="paid_only">Paid Only</option></select></div><div class="field"><label>Maximum Results</label><input id="max" type="number" min="1" max="20" value="5"></div><div class="field"><label>Search Depth</label><select id="depth"><option>basic</option><option>advanced</option></select></div></div><div class="notice">Dashboard tests call providers directly without cache, allowing you to verify API keys and upstream connectivity.</div><p><button class="btn primary" id="send" onclick="test()">▶ Send Test Request</button></p><div id="testmsg"></div></div><div class="card"><h3>Response <span class="pill" id="teststatus">WAITING</span></h3><div class="formgrid"><div>Latency<br><b id="testtime">—</b></div><div>Provider<br><b id="testprovider">—</b></div></div><h3 style="margin-top:22px">Response JSON</h3><pre class="result" id="output">The response will appear here…</pre></div></div></section>
<section id="keys" class="page"><div class="card"><div style="display:flex;justify-content:space-between;align-items:center"><div><h3>Provider API Keys</h3><div class="muted">Keys are encrypted in PostgreSQL and will never be shown in plain text again</div></div><button class="btn primary" onclick="modal(true)">＋ Add Key</button></div><div class="table"><table><thead><tr><th>PROVIDER</th><th>KEY</th><th>Status</th><th>Requests</th><th>Errors</th><th>Last Used</th><th>Actions</th></tr></thead><tbody id="keytable"></tbody></table></div></div><div class="notice">Keys are encrypted with Fernet. Keep ADMIN_SECRET_KEY safe; changing it will make existing provider keys unreadable.</div></section>
<section id="reports" class="page"><div class="toolbar"><select id="reportrange" onchange="reports()"><option value="24">Last 24 hours</option><option value="168">Last 7 days</option><option value="720">Last 30 days</option></select></div><div class="grid stats"><div class="card"><div class="stat-label">Total Requests</div><div class="value" id="rtotal">—</div></div><div class="card"><div class="stat-label">Successful Requests</div><div class="value" id="rok">—</div></div><div class="card"><div class="stat-label">Failed Requests</div><div class="value" id="rfail">—</div></div><div class="card"><div class="stat-label">Error Rate</div><div class="value" id="rerrpct">—</div></div><div class="card"><div class="stat-label">Cache Hit Rate</div><div class="value" id="rcache">—</div><div class="muted">Redis aggregate metrics</div></div></div><div class="grid two"><div class="card"><h3>Requests / Failures</h3><canvas class="chart" id="rtrend"></canvas></div><div class="card"><h3>Provider Success Rate</h3><div id="rproviders"></div></div></div><div class="card" style="margin-top:15px"><h3>Error Type Distribution</h3><div id="errors"></div></div></section>
<section id="health" class="page"><div class="grid stats"><div class="card"><div class="stat-label">Healthy Providers</div><div class="value" id="healthok">—</div><div class="muted">Recent requests succeeded and an available key exists</div></div><div class="card"><div class="stat-label">Unhealthy Providers</div><div class="value" id="healthbad">—</div><div class="muted">Recent requests failed or no available key exists</div></div><div class="card"><div class="stat-label">Untested Providers</div><div class="value" id="healthunknown">—</div><div class="muted">No request records yet</div></div><div class="card"><div class="stat-label">Monitoring Window</div><div class="value" style="font-size:20px">24 hours</div><div class="muted">Recent requests and key status</div></div></div><div class="card"><h3>Provider Health</h3><div class="muted" style="margin-bottom:14px">Based on request results, error rates, and available keys over the last 24 hours. This does not actively probe upstream services.</div><div class="table"><table><thead><tr><th>PROVIDER</th><th>Status</th><th>Available Keys</th><th>Recent Requests</th><th>Success Rate</th><th>Latest Errors</th></tr></thead><tbody id="healthtable"></tbody></table></div></div></section><section id="system" class="page"><div class="grid stats"><div class="card"><div class="stat-label">PostgreSQL</div><div class="value" id="sysdb">—</div><div class="muted" id="sysdbdetail">Connection check</div></div><div class="card"><div class="stat-label">Redis</div><div class="value" id="sysredis">—</div><div class="muted" id="sysredisdetail">Connection check</div></div><div class="card"><div class="stat-label">Runtime Environment</div><div class="value" id="sysenv">—</div><div class="muted">Application environment</div></div><div class="card"><div class="stat-label">Cache</div><div class="value" id="syscache">—</div><div class="muted" id="syscachedetail">Redis Search Cache</div></div></div><div class="card"><h3>Runtime Configuration (sensitive values hidden)</h3><div class="table"><table><thead><tr><th>Setting</th><th>Current Value</th><th>Description</th></tr></thead><tbody id="systemconfig"></tbody></table></div><div class="toolbar" style="margin-top:14px"><button class="btn primary" onclick="systemStatus()">Check Again</button></div></div></section><section id="logs" class="page"><div class="card"><h3>Request Logs</h3><div class="toolbar"><select id="logprovider" onchange="logs()"><option value="">All Providers</option><option>tavily</option><option>brave</option><option>ddgs</option><option>searxng</option></select><select id="logstatus" onchange="logs()"><option value="">All Statuses</option><option value="success">Success</option><option value="error">Failed</option></select></div><div class="table"><table><thead><tr><th>Timestamp</th><th>Provider</th><th>Status</th><th>Latency</th><th>Query Hash</th><th>Error Type</th></tr></thead><tbody id="logtable"></tbody></table></div></div></section>
</main></div><div class="modal" id="modal"><form onsubmit="savekey(event)"><h3>Add Provider Key</h3><div class="field"><label>Provider</label><select id="newprovider"><option value="tavily">Tavily</option><option value="brave">Brave</option></select></div><div class="field"><label>API Key</label><input id="newkey" type="password" autocomplete="off" required></div><div class="notice">After saving, only a masked value is shown. The original key cannot be retrieved.</div><div id="keymsg"></div><button class="btn" type="button" onclick="modal(false)">Cancel</button> <button class="btn primary">Save</button></form></div>
<script>
const el=id=>document.getElementById(id);const fmt=n=>Number(n||0).toLocaleString();const pct=(a,b)=>b?(100*a/b).toFixed(1)+'%':'0%';const date=n=>n?new Date(n*1000).toLocaleString():'—';
async function api(path,opt){let r=await fetch('/api'+path,{headers:{'Content-Type':'application/json'},...opt});if(r.status===401){location='/';throw Error('Your session has expired')}let d=await r.json();if(!r.ok)throw Error(d.detail||'RequestsFailed');return d}
function go(p,b){document.querySelectorAll('.page').forEach(x=>x.classList.toggle('active',x.id===p));document.querySelectorAll('.nav button').forEach(x=>x.classList.toggle('active',x===b));el('title').textContent=({overview:'Overview',testing:'API Playground',keys:'Providers & Keys',reports:'Reports',logs:'Request Logs',health:'Provider Health',system:'System Status'})[p];if(p==='overview')overview();if(p==='keys')loadkeys();if(p==='reports')reports();if(p==='logs')logs();if(p==='health')health();if(p==='system')systemStatus()}
function chart(id,labels,vals,errs){let c=el(id),ctx=c.getContext('2d'),w=c.clientWidth,h=c.clientHeight,d=window.devicePixelRatio||1;c.width=w*d;c.height=h*d;ctx.scale(d,d);let max=Math.max(1,...vals,...(errs||[])),L=32,T=12,B=25,IW=w-L-8,IH=h-T-B;ctx.font='10px system-ui';ctx.fillStyle='#8293af';ctx.strokeStyle='#293750';for(let j=0;j<4;j++){let y=T+IH*j/3;ctx.beginPath();ctx.moveTo(L,y);ctx.lineTo(w-8,y);ctx.stroke();ctx.fillText(Math.round(max*(1-j/3)),2,y+3)}function line(a,color){ctx.beginPath();a.forEach((v,i)=>{let x=L+(a.length<2?IW/2:IW*i/(a.length-1)),y=T+IH*(1-v/max);i?ctx.lineTo(x,y):ctx.moveTo(x,y)});ctx.strokeStyle=color;ctx.lineWidth=2;ctx.stroke()}line(vals,'#8290ff');if(errs)line(errs,'#f17b8c');labels.forEach((x,i)=>{if(i%Math.max(1,Math.ceil(labels.length/6))===0){ctx.fillStyle='#8293af';ctx.fillText(x,L+IW*i/Math.max(1,labels.length-1)-10,h-5)}})}
function bars(id,rows,metric){let sum=rows.reduce((a,x)=>a+(x[metric]||0),0)||1;el(id).innerHTML=rows.map(x=>'<div class="barrow"><b>'+x.provider+'</b><div class="bar"><i style="width:'+(100*(x[metric]||0)/sum)+'%"></i></div><span>'+fmt(x[metric])+'</span></div>').join('')||'<div class="empty">No data available</div>'}
async function overview(){try{let d=await api('/overview?hours='+el('range').value);el('total').textContent=fmt(d.total);el('success').textContent=pct(d.success,d.total);el('latency').textContent=Math.round(d.avg_latency_ms)+' ms';el('keys').textContent=d.ready_keys+' / '+d.total_keys;chart('trend',d.trend.map(x=>x.label),d.trend.map(x=>x.requests));bars('distribution',d.providers,'requests');el('provider-table').innerHTML=d.providers.map(x=>'<tr><td>'+x.provider+'</td><td>'+x.total_keys+'</td><td>'+x.ready_keys+'</td><td>'+fmt(x.requests)+'</td><td>'+fmt(x.errors)+'</td><td>'+pct(x.requests-x.errors,x.requests)+'</td></tr>').join('')||'<tr><td colspan="6" class="empty">No data available</td></tr>'}catch(e){console.error(e)}}
async function test(){let b=el('send');b.disabled=true;b.textContent='Sending…';el('teststatus').textContent='RUNNING';try{let d=await api('/test',{method:'POST',body:JSON.stringify({query:el('query').value,max_results:Number(el('max').value),provider:el('provider').value,strategy:el('strategy').value,search_depth:el('depth').value})});el('teststatus').textContent='SUCCESS';el('teststatus').className='pill ok';el('testtime').textContent=d.latency_ms+' ms';el('testprovider').textContent=d.provider;el('output').textContent=JSON.stringify(d,null,2);el('testmsg').innerHTML='<div class="notice">Request succeeded. Metrics updated.</div>'}catch(e){el('teststatus').textContent='ERROR';el('teststatus').className='pill bad';el('output').textContent=e.message;el('testmsg').textContent=e.message}finally{b.disabled=false;b.textContent='▶ Send Test Request'}}
function modal(show){el('modal').classList.toggle('open',show)}
async function savekey(e){e.preventDefault();try{await api('/keys',{method:'POST',body:JSON.stringify({provider:el('newprovider').value,key:el('newkey').value})});el('newkey').value='';modal(false);loadkeys()}catch(x){el('keymsg').textContent=x.message}}
async function loadkeys(){try{let d=await api('/keys');el('keytable').innerHTML=d.keys.map(k=>'<tr><td>'+k.provider+'</td><td><code>••••••••'+k.key_hash.slice(-4)+'</code></td><td><span class="pill '+(k.enabled?'ok':'')+'">'+(k.enabled?'Enabled':'Disabled')+'</span></td><td>'+fmt(k.total_requests)+'</td><td>'+fmt(k.total_errors)+'</td><td>'+date(k.last_used_at)+'</td><td><button class="btn" onclick="togglekey('+k.id+','+(!k.enabled)+')">'+(k.enabled?'Disable':'Enable')+'</button> <button class="btn danger" onclick="delkey('+k.id+')">Delete</button></td></tr>').join('')||'<tr><td colspan="7" class="empty">No keys yet. Add a provider key to get started.</td></tr>'}catch(e){console.error(e)}}
async function togglekey(id,v){await api('/keys/'+id,{method:'PATCH',body:JSON.stringify({enabled:v})});loadkeys()}async function delkey(id){if(confirm('Are you sure you want to delete this key?')){await api('/keys/'+id,{method:'DELETE'});loadkeys()}}
async function reports(){try{let d=await api('/reports?hours='+el('reportrange').value);el('rtotal').textContent=fmt(d.total);el('rok').textContent=fmt(d.success);el('rfail').textContent=fmt(d.errors);el('rerrpct').textContent=pct(d.errors,d.total);el('rcache').textContent=d.cache_hit_rate+'%';chart('rtrend',d.trend.map(x=>x.label),d.trend.map(x=>x.requests),d.trend.map(x=>x.errors));el('rproviders').innerHTML=d.providers.map(x=>'<div class="barrow"><b>'+x.provider+'</b><div class="bar"><i style="width:'+x.success_rate+'%"></i></div><span>'+x.success_rate+'%</span></div>').join('')||'<div class="empty">No data available</div>';el('errors').innerHTML=d.error_types.map(x=>'<div class="barrow"><b>'+x.error_type+'</b><div class="bar"><i style="width:'+100*x.count/Math.max(1,d.errors)+'%"></i></div><span>'+x.count+'</span></div>').join('')||'<div class="empty">No error records</div>'}catch(e){console.error(e)}}
async function systemStatus(){try{let d=await api('/system/status');el('sysdb').textContent=d.services.postgres.status==='ok'?'Healthy':'Unhealthy';el('sysdbdetail').textContent=d.services.postgres.latency_ms+' ms';el('sysredis').textContent=d.services.redis.status==='ok'?'Healthy':'Unhealthy';el('sysredisdetail').textContent=d.services.redis.latency_ms+' ms';el('sysenv').textContent=d.environment;el('syscache').textContent=d.cache.enabled?'Enabled':'Disabled';el('syscachedetail').textContent='TTL '+d.cache.ttl_seconds+' seconds';el('systemconfig').innerHTML=d.config.map(x=>'<tr><td>'+x.name+'</td><td>'+x.value+'</td><td>'+x.description+'</td></tr>').join('')}catch(e){console.error(e)}}async function health(){try{let d=await api('/health/providers');el('healthok').textContent=d.summary.healthy;el('healthbad').textContent=d.summary.unhealthy;el('healthunknown').textContent=d.summary.unknown;el('healthtable').innerHTML=d.providers.map(x=>'<tr><td>'+x.provider+'</td><td><span class="pill '+(x.status==='healthy'?'ok':x.status==='unhealthy'?'bad':'')+'">'+({healthy:'Healthy',unhealthy:'Unhealthy',unknown:'Not tested'}[x.status])+'</span></td><td>'+x.ready_keys+' / '+x.total_keys+'</td><td>'+fmt(x.requests)+'</td><td>'+x.success_rate+'%</td><td>'+(x.last_error||'—')+'</td></tr>').join('')||'<tr><td colspan="6" class="empty">No providers available</td></tr>'}catch(e){console.error(e)}}async function logs(){try{let q=new URLSearchParams();if(el('logprovider').value)q.set('provider',el('logprovider').value);if(el('logstatus').value)q.set('status',el('logstatus').value);let d=await api('/logs?'+q);el('logtable').innerHTML=d.logs.map(x=>'<tr><td>'+date(x.created_at)+'</td><td>'+x.provider+'</td><td><span class="pill '+(x.status==='success'?'ok':'bad')+'">'+x.status+'</span></td><td>'+x.latency_ms+' ms</td><td>'+x.query_hash.slice(0,16)+'…</td><td>'+(x.error_type||'—')+'</td></tr>').join('')||'<tr><td colspan="6" class="empty">No logs available</td></tr>'}catch(e){console.error(e)}}
async function refresh(){let active=document.querySelector('.page.active');if(!active)return;let page=active.id;if(page==='overview')await overview();else if(page==='keys')await loadkeys();else if(page==='reports')await reports();else if(page==='logs')await logs();else if(page==='health')await health();else if(page==='system')await systemStatus()}async function logout(){try{await fetch('/logout',{method:'POST'});location='/'}catch(e){location='/'}}fetch('/api/overview').then(()=>overview()).catch(()=>{});
</script></body></html>"""


class ProviderKeyCreate(BaseModel):
    provider: Literal["tavily", "brave"]
    key: str = Field(min_length=8, max_length=1000)


class ProviderKeyUpdate(BaseModel):
    enabled: bool


class AdminSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    max_results: int = Field(default=5, ge=1, le=20)
    provider: Literal["auto", "tavily", "brave", "ddgs", "searxng"] = "auto"
    strategy: Literal["free_first", "paid_first", "free_only", "paid_only"] = "free_first"
    search_depth: Literal["basic", "advanced"] = "basic"



def mount_admin(app: FastAPI, pool, cache=None) -> APIRouter | None:
    if not all((settings.admin_username, settings.admin_password, settings.admin_secret_key)):
        return None
    app.add_middleware(SessionMiddleware, secret_key=settings.admin_secret_key,
                       same_site="lax", https_only=settings.environment.lower() == "production")
    router = APIRouter()

    @router.get("/", response_class=HTMLResponse, include_in_schema=False)
    async def login_page(request: Request):
        if request.session.get("admin_authenticated") is True:
            return HTMLResponse(DASHBOARD)
        return HTMLResponse(LOGIN.replace("{error}", ""))

    @router.post("/login", response_class=HTMLResponse, include_in_schema=False)
    async def login(request: Request):
        form = await request.form()
        valid = secrets.compare_digest(str(form.get("username", "")), settings.admin_username)
        valid = valid and secrets.compare_digest(str(form.get("password", "")), settings.admin_password)
        if not valid:
            return HTMLResponse(LOGIN.replace("{error}", '<p class="error">Invalid username or password</p>'), status_code=401)
        request.session.clear()
        request.session["admin_authenticated"] = True
        return HTMLResponse(DASHBOARD)

    @router.post("/logout", include_in_schema=False)
    async def logout(request: Request):
        request.session.clear()
        return {"logged_out": True}

    @router.get("/api/overview")
    async def overview(request: Request, hours: int = 24):
        _authenticated(request)
        hours = hours if hours in (24, 168, 720) else 24
        since = time.time() - hours * 3600
        with database.connect() as conn:
            summary = conn.execute("""SELECT COUNT(*) total,
                COUNT(*) FILTER(WHERE status='success') success,
                COUNT(*) FILTER(WHERE status='error') errors,
                COALESCE(AVG(latency_ms),0) avg_latency_ms
                FROM request_logs WHERE created_at >= %s""", (since,)).fetchone()
            trend = conn.execute("""SELECT date_trunc(%s,to_timestamp(created_at)) bucket,COUNT(*) requests
                FROM request_logs WHERE created_at >= %s GROUP BY bucket ORDER BY bucket""",
                ("hour" if hours == 24 else "day", since)).fetchall()
            rows = conn.execute("""SELECT provider,COUNT(*) requests,
                COUNT(*) FILTER(WHERE status='error') errors FROM request_logs
                WHERE created_at >= %s GROUP BY provider ORDER BY requests DESC""", (since,)).fetchall()
            key_rows = conn.execute("""SELECT provider,COUNT(*) total_keys,
                COUNT(*) FILTER(WHERE enabled AND (cooldown_until IS NULL OR cooldown_until<=%s)) ready_keys
                FROM api_keys WHERE key_value<>'' GROUP BY provider""", (time.time(),)).fetchall()
        keys = {x["provider"]: x for x in key_rows}
        providers = [{"provider": x["provider"], "requests": int(x["requests"]),
            "errors": int(x["errors"]), "total_keys": int(keys.get(x["provider"], {}).get("total_keys", 0)),
            "ready_keys": int(keys.get(x["provider"], {}).get("ready_keys", 0))} for x in rows]
        for name, x in keys.items():
            if name not in {p["provider"] for p in providers}:
                providers.append({"provider": name, "requests": 0, "errors": 0,
                    "total_keys": int(x["total_keys"]), "ready_keys": int(x["ready_keys"])})
        cache_hits = cache_misses = 0
        if cache is not None:
            try:
                cache_hits = int(cache.client.get("osp:metrics:cache_hits") or 0)
                cache_misses = int(cache.client.get("osp:metrics:cache_misses") or 0)
            except Exception:
                pass
        cache_total = cache_hits + cache_misses
        return {"total": int(summary["total"]), "success": int(summary["success"]),
            "errors": int(summary["errors"]), "cache_hits": cache_hits, "cache_misses": cache_misses,
            "cache_hit_rate": round(cache_hits / cache_total * 100, 1) if cache_total else 0, "avg_latency_ms": float(summary["avg_latency_ms"]),
            "total_keys": sum(int(x["total_keys"]) for x in key_rows),
            "ready_keys": sum(int(x["ready_keys"]) for x in key_rows), "providers": providers,
            "trend": [{"label": x["bucket"].strftime("%H:%M" if hours == 24 else "%m-%d"),
                       "requests": int(x["requests"])} for x in trend]}

    @router.get("/api/keys")
    async def list_keys(request: Request):
        _authenticated(request)
        with database.connect() as conn:
            rows = conn.execute("""SELECT id,provider,key_hash,enabled,last_used_at,total_requests,
                total_errors,cooldown_until,consecutive_failures FROM api_keys ORDER BY provider,id""").fetchall()
        return {"keys": [dict(x) for x in rows]}

    @router.post("/api/keys")
    async def create_key(request: Request, body: ProviderKeyCreate):
        _authenticated(request)
        value = body.key.strip()
        digest = hashlib.sha256(value.encode()).hexdigest()
        encrypted = encrypt_provider_key(value)
        with database.connect() as conn:
            existing = conn.execute("SELECT id FROM api_keys WHERE provider=%s AND key_hash=%s",
                                    (body.provider, digest)).fetchone()
            if existing:
                conn.execute("""UPDATE api_keys SET key_value=%s,enabled=TRUE,cooldown_until=NULL,
                    consecutive_failures=0 WHERE id=%s""", (encrypted, existing["id"]))
                return {"id": existing["id"], "updated": True}
            row = conn.execute("""INSERT INTO api_keys(provider,key_hash,key_value,enabled)
                VALUES(%s,%s,%s,TRUE) RETURNING id""", (body.provider, digest, encrypted)).fetchone()
        return {"id": row["id"], "created": True}

    @router.patch("/api/keys/{key_id}")
    async def update_key(request: Request, key_id: int, body: ProviderKeyUpdate):
        _authenticated(request)
        with database.connect() as conn:
            row = conn.execute("UPDATE api_keys SET enabled=%s WHERE id=%s RETURNING id",
                               (body.enabled, key_id)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Provider key not found.")
        return {"updated": True, "id": key_id}

    @router.delete("/api/keys/{key_id}")
    async def delete_key(request: Request, key_id: int):
        _authenticated(request)
        with database.connect() as conn:
            row = conn.execute("DELETE FROM api_keys WHERE id=%s RETURNING id", (key_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Provider key not found.")
        return {"deleted": True, "id": key_id}

    @router.post("/api/test")
    async def test_search(request: Request, body: AdminSearchRequest):
        _authenticated(request)
        started = time.monotonic()
        try:
            result = await pool.search(body.query, body.max_results, provider=body.provider,
                strategy=body.strategy, search_depth=body.search_depth)
            return {"provider": result.provider, "results": [x.__dict__ for x in result.results],
                    "latency_ms": int((time.monotonic() - started) * 1000), "cached": False}
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @router.get("/api/reports")
    async def reports(request: Request, hours: int = 24):
        _authenticated(request)
        hours = hours if hours in (24, 168, 720) else 24
        since = time.time() - hours * 3600
        bucket = "hour" if hours == 24 else "day"
        with database.connect() as conn:
            summary = conn.execute("""SELECT COUNT(*) total,
                COUNT(*) FILTER(WHERE status='success') success,COUNT(*) FILTER(WHERE status='error') errors
                FROM request_logs WHERE created_at >= %s""", (since,)).fetchone()
            trend = conn.execute("SELECT date_trunc('" + bucket + "',to_timestamp(created_at)) bucket,"
                "COUNT(*) requests,COUNT(*) FILTER(WHERE status='error') errors FROM request_logs "
                "WHERE created_at >= %s GROUP BY bucket ORDER BY bucket", (since,)).fetchall()
            providers = conn.execute("""SELECT provider,COUNT(*) requests,
                COUNT(*) FILTER(WHERE status='success') success FROM request_logs
                WHERE created_at >= %s GROUP BY provider ORDER BY requests DESC""", (since,)).fetchall()
            errors = conn.execute("""SELECT COALESCE(error_type,'Unknown') error_type,COUNT(*) count
                FROM request_logs WHERE created_at >= %s AND status='error'
                GROUP BY error_type ORDER BY count DESC LIMIT 10""", (since,)).fetchall()
        return {"total": int(summary["total"]), "success": int(summary["success"]),
            "errors": int(summary["errors"]),
            "trend": [{"label": x["bucket"].strftime("%H:%M" if hours == 24 else "%m-%d"),
                "requests": int(x["requests"]), "errors": int(x["errors"])} for x in trend],
            "providers": [{"provider": x["provider"], "requests": int(x["requests"]),
                "success_rate": round(int(x["success"]) / int(x["requests"]) * 100, 1)} for x in providers],
            "error_types": [{"error_type": x["error_type"], "count": int(x["count"])} for x in errors]}

    @router.get("/api/system/status")
    async def system_status(request: Request):
        _authenticated(request)
        services = {}
        for name, check in (
            ("postgres", lambda: database.connect()),
            ("redis", lambda: cache.client),
        ):
            started = time.monotonic()
            try:
                if name == "postgres":
                    with check() as conn:
                        conn.execute("SELECT 1")
                else:
                    if cache is None:
                        raise RuntimeError("Redis cache is not configured")
                    check().ping()
                services[name] = {"status": "ok", "latency_ms": round((time.monotonic() - started) * 1000, 1)}
            except Exception:
                services[name] = {"status": "error", "latency_ms": round((time.monotonic() - started) * 1000, 1)}
        return {
            "environment": settings.environment,
            "cache": {"enabled": settings.cache_ttl_seconds > 0, "ttl_seconds": settings.cache_ttl_seconds},
            "services": services,
            "config": [
                {"name": "Search Cache TTL", "value": f"{settings.cache_ttl_seconds} seconds", "description": "0 disables search caching"},
                {"name": "Request Timeout", "value": f"{settings.request_timeout_seconds} seconds", "description": "Upstream search request timeout"},
                {"name": "Provider Retries", "value": settings.max_retries_per_provider, "description": "Maximum retries per provider"},
                {"name": "Log Retention", "value": f"{settings.request_log_retention_days} days", "description": "How long request logs are retained"},
                {"name": "Default Requests per Minute", "value": settings.default_rate_limit_per_minute, "description": "Default rate limit for new developer keys"},
                {"name": "Default Daily Quota", "value": settings.default_daily_limit, "description": "Default daily request quota for new developer keys"},
                {"name": "Require API Key", "value": "Yes" if settings.require_api_key else "No", "description": "Whether search requests require a developer API key"},
                {"name": "DDGS Free Search", "value": "Enable" if settings.ddgs_enabled else "Disabled", "description": "Whether the DDGS provider is enabled"},
                {"name": "SearXNG", "value": "Configured" if settings.searxng_base_url else "Not Configured", "description": "Only configuration status is shown; service URLs are hidden"},
            ],
        }

    @router.get("/api/health/providers")
    async def provider_health(request: Request):
        _authenticated(request)
        since = time.time() - 24 * 3600
        with database.connect() as conn:
            keys = conn.execute("""SELECT provider,COUNT(*) total_keys,
                COUNT(*) FILTER(WHERE enabled AND (cooldown_until IS NULL OR cooldown_until<=%s)) ready_keys
                FROM api_keys WHERE key_value<>'' GROUP BY provider""", (time.time(),)).fetchall()
            activity = conn.execute("""SELECT provider,COUNT(*) requests,
                COUNT(*) FILTER(WHERE status='success') successes,
                (array_agg(error_type ORDER BY created_at DESC)
                    FILTER(WHERE status='error'))[1] last_error,
                MAX(created_at) last_request
                FROM request_logs WHERE created_at >= %s GROUP BY provider""", (since,)).fetchall()
        key_map = {x["provider"]: x for x in keys}
        activity_map = {x["provider"]: x for x in activity}
        names = sorted(set(key_map) | set(activity_map) | {"ddgs", "searxng"})
        providers = []
        for name in names:
            k, a = key_map.get(name), activity_map.get(name)
            total_keys = int(k["total_keys"]) if k else 0
            ready_keys = int(k["ready_keys"]) if k else 0
            requests = int(a["requests"]) if a else 0
            success = int(a["successes"]) if a else 0
            status = "unknown" if requests == 0 else (
                "healthy" if success > 0 and (name in ("ddgs", "searxng") or ready_keys > 0)
                else "unhealthy"
            )
            providers.append({"provider": name, "status": status,
                "total_keys": total_keys, "ready_keys": ready_keys,
                "requests": requests,
                "success_rate": round(success / requests * 100, 1) if requests else 0,
                "last_error": a["last_error"] if a else None,
                "last_request": a["last_request"] if a else None})
        return {"summary": {
            "healthy": sum(x["status"] == "healthy" for x in providers),
            "unhealthy": sum(x["status"] == "unhealthy" for x in providers),
            "unknown": sum(x["status"] == "unknown" for x in providers)},
            "providers": providers}

    @router.get("/api/logs")
    async def logs(request: Request, provider: str | None = None, status: str | None = None, limit: int = 100):
        _authenticated(request)
        clauses, params = [], []
        if provider:
            clauses.append("provider=%s")
            params.append(provider)
        if status in ("success", "error"):
            clauses.append("status=%s")
            params.append(status)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        params.append(min(max(limit, 1), 500))
        with database.connect() as conn:
            rows = conn.execute("SELECT id,provider,status,latency_ms,query_hash,created_at,error_type "
                "FROM request_logs" + where + " ORDER BY created_at DESC LIMIT %s", params).fetchall()
        return {"logs": [dict(x) for x in rows]}

    app.include_router(router)
    return router
