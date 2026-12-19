const $=id=>document.getElementById(id)
const esc=s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const hosted=document.body.dataset.hosted==='1', connected=document.body.dataset.connected==='1'
const api=async(url,body,headers={})=>{const r=await fetch('/api/'+url,body?{method:'POST',headers:{'Content-Type':'application/json',...headers},body:JSON.stringify(body)}:{});if(!r.ok)throw Error(await r.text());return r.json()}
const metric=(label,v)=>'<div class="metric">'+label+'<b>'+v+'</b></div>'
const mean=(rs,k)=>rs.length?(rs.reduce((s,r)=>s+r[k],0)/rs.length).toFixed(2):'—'
const rate=(n,total)=>total?Math.round(100*n/total)+'%':'—'
const stamp=t=>new Date(t*1000).toLocaleString()
const badge=s=>'<span class="status '+(s==='VERIFIED_FIX'?'ok':'')+'">'+esc(s.replaceAll('_',' '))+'</span>'
let healthTimer;let mode='issue',stream,timer
const drafts={issue:'',repo:'',traceback:'',test:''}
let rows=[],lastList='',ready
function example(){
 const repo=matchMedia('(max-width: 455px)').matches?'a/b':'owner/repo'
 $('url').placeholder='https://github.com/'+repo+(mode==='issue'?'/issues/'+(repo==='a/b'?'7':'42'):'')
}
example()
window.addEventListener('resize',example)
function message(error){
 try{const detail=JSON.parse(error.message).detail;if(typeof detail==='string')return detail;return detail.map(e=>e.msg.replace('Value error, ','')).join(' ')}
 catch{return error.message==='Failed to fetch'?'Cannot reach Trace. Check that debugagent serve is running.':error.message}
}
window.onunhandledrejection=e=>{$('error').textContent=message(e.reason)}
$('tabs').onclick=e=>{
 const next=e.target.closest('button')?.dataset.mode
 if(!next||mode===next)return
 drafts[mode==='issue'?'issue':'repo']=$('url').value
 if(mode!=='issue')drafts[mode]=$('bodyText').value
 mode=next
 for(const b of $('tabs').children){
  b.classList.toggle('on',b.dataset.mode===mode)
  b.setAttribute('aria-pressed',String(b.dataset.mode===mode))
 }
 $('formError').textContent=''
 $('url').value=drafts[mode==='issue'?'issue':'repo']
 $('bodyText').value=mode==='issue'?'':drafts[mode]
 $('hint').hidden=mode!=='issue'
 $('extra').hidden=mode==='issue'
 $('bodyText').required=mode!=='issue'
 $('urlLabel').textContent=mode==='issue'?'Repository or issue URL':'Repository URL'
 example()
 $('kind').textContent=mode==='test'?'Pytest node ID':'Python traceback'
 health()
 $('bodyText').placeholder=mode==='test'?'tests/test_cart.py::test_discount':'Traceback (most recent call last)…'
}
async function health(){
 try{
  const h=await api('health')
  const baseline=!hosted&&!connected&&mode==='issue'&&!$('url').value.includes('/issues/')
  ready=h.docker&&(connected||baseline)
  if(baseline&&h.docker){$('cloudStatus').textContent='Repository checks run locally without login. Connect for AI repairs.'}
  else
  $('cloudStatus').textContent=h.docker?'':(hosted?'Cloud worker unavailable.':'Start Docker Desktop for live runs. The demo works offline.')
 }catch{ready=false;$('cloudStatus').textContent='Worker unavailable.'}
 $('form').querySelector('.primary').disabled=!ready
}
$('form').onsubmit=async e=>{
 e.preventDefault()
 const submit=$('form').querySelector('.primary')
 if(submit.disabled)return
 submit.disabled=true;submit.classList.add("pending")
 try{
  await health()
  if(!ready)return
  const link=$('url').value.trim().replace(/\/+$/,'')
  const data=mode==='issue'?(link.includes('/issues/')?{issue:link}:{repo:link}):{repo:$('url').value,[mode]:$('bodyText').value}
  location.hash=(await api('runs',data,{'X-Trace-Free':'1'})).id
 }catch(error){$('formError').textContent=message(error)}
 finally{submit.disabled=!ready;submit.classList.remove("pending")}
}
const empty='<div class="empty"><svg class="graph" viewBox="0 0 285 64" fill="none" aria-hidden="true"><g stroke="#53585f" stroke-width="1.6"><path stroke-dasharray="3 4" d="M4 39h53m170 0h54"/><path d="M57 39h170M90 39c18 0 15-23 33-23h41c18 0 15 23 33 23"/><g fill="#101113"><circle cx="57" cy="39" r="5"/><circle cx="90" cy="39" r="5"/><circle cx="197" cy="39" r="5"/><circle cx="227" cy="39" r="5"/></g></g><circle cx="143" cy="16" r="8" fill="#101113" stroke="#ff9168" stroke-width="2"/><circle cx="143" cy="16" r="3" fill="#ff9168"/></svg><b>No runs yet</b><p>Each investigation records the failing test, repair attempts and verification results.</p></div>'
function renderRuns(){
 const query=$('filter').value.trim().toLowerCase()
 const list=rows.filter(x=>[x.title,x.id,x.status.replaceAll('_',' '),x.status].join(' ').toLowerCase().includes(query))
 $('count').textContent=query?list.length+' of '+rows.length:rows.length||''
 $('history').innerHTML=list.map(x=>'<a class="row" href="#'+x.id+'"><b>'+esc(x.title)+'</b>'+badge(x.status)+'<small class="runid">'+x.id.slice(0,8)+'</small><small>'+stamp(x.created)+'</small><small>$'+x.cost.toFixed(4)+'</small></a>').join('')||(rows.length?'<p class="empty">No matching runs. Try another repository or status.</p>':empty)
}
$('filter').oninput=renderRuns
async function home(){
 let data
 try{data=await api('runs')}
 catch(e){$('error').textContent=message(e);if(!lastList)$('history').textContent='Run history unavailable';return}
 if($('home').hidden)return
 $('error').textContent=''
 const fingerprint=JSON.stringify(data)
 if(lastList===fingerprint)return
 lastList=fingerprint
 rows=data.map(x=>{const d=JSON.parse(x.input);return {...x,title:(d.issue||d.repo).slice(19)}})
 const done=rows.filter(x=>x.finished&&x.arm==='agent'&&!x.parent)
 $('stats').hidden=!rows.length
 $('filter').hidden=!rows.length
 $('stats').innerHTML=metric('Completed investigations',done.length)+metric('Verified fixes',rate(done.filter(x=>x.status==='VERIFIED_FIX').length,done.length))+metric('Mean duration',done.length?mean(done.map(x=>({t:x.finished-x.started})),'t')+'s':'—')+metric('Total model spend','$'+rows.reduce((a,x)=>a+x.cost,0).toFixed(3))
 renderRuns()
}

const panel=(title,text)=>'<article><h2>'+title+'</h2><pre>'+esc(text)+'</pre></article>'
const log=e=>'<small>'+stamp(e.ts)+'</small><pre>'+esc(e.message)+'</pre>'
async function detail(id){
 const path='runs/'+id,demo=id==='demo',r=demo?await (await fetch('/static/demo.json')).json():await api(path),a=r.evidence,d=JSON.parse(r.input),m=JSON.parse(a['metadata.json']||'{}'),v=JSON.parse(a['verification.json']||'{}')
 if(location.hash!=='#'+id)return
 const reason=r.events.at(-2)?.message
 const label=m.error?.split(' failed.')[0]
 const status=r.status==='ENVIRONMENT_ERROR'?(reason==='ValueError: Download limit'?'Download limit exceeded':label?label+' failed':r.status):r.status
 let html='<a class="back" href="#home">← All runs</a><h1>'+esc((d.issue||d.repo).slice(19))+'</h1>'+badge(status)+' <small id="elapsed"></small> <small> · $'+r.cost.toFixed(5)+' · '+r.tokens+' tokens · '+r.attempts.length+' attempts</small><div class="actions">'
 if(demo)html='<a class="back" href="#home">← All runs</a><h1>Demo: double(2) returns 2</h1><p>Recorded Docker replay with a scripted fix. No live AI call.</p><div class="actions"><a class="button primary" download="fix.patch" href="/static/demo.patch">Download sample patch</a><small id="elapsed"></small>'
 if(!r.finished)html+='<button id="cancel">Cancel</button>'
 if(!demo&&a['fix.patch']&&a['regression_test.py'])html+='<button id="replay">Replay</button>'
 if(!demo&&r.status==='VERIFIED_FIX')html+='<a class="button primary" href="/api/'+path+'/patch">Download patch</a>'
 if(!demo&&v.outcome)html+='<a class="button" href="/api/'+path+'/report">Report</a>'
 html+='</div>'
 if(m.download?.message)html+=panel('Repository files',m.download.message)
 if(m.profile)html+=panel('Test environment',m.profile)
 const last=r.events.at(-2)?.message
 if(!demo&&r.finished&&r.status!=='VERIFIED_FIX')html+=panel('Run result',m.error||(last==='ValueError: Download limit'?'This earlier run exceeded the 60 MB download limit. Start a new run to skip large assets.':last)||r.status)
 html+=panel('Report input',m.body||d.issue||d.traceback||d.test||d.repo)
 if(m.test)html+=panel('Investigation',m.test.path+'\n'+m.test.cause+'\n'+(m.review||''))
 if(v.checks)html+='<article><h2>Verification</h2><ul class="checks">'+(Object.entries(v.checks).map(([k,b])=>'<li><span class="'+(b?'ok':'minus')+'">'+(b?'Pass':'Fail')+'</span>'+esc(k.replaceAll('_',' '))+'</li>').join('')||'<li>No checks completed</li>')+'</ul></article>'
 if(a['fix.patch'])html+='<article><h2>Patch</h2><pre class="diff">'+a['fix.patch'].split('\n').map(l=>'<span class="'+(l.startsWith('+')?'plus':l.startsWith('-')?'minus':'')+'">'+esc(l)+'</span>').join('')+'</pre></article>'
 for(let k of ['regression_test.py','before.log','after.log'])if(a[k])html+=panel(k,a[k])
 $('detail').classList.toggle('working',!r.finished)
 $('detail').innerHTML=html+'<article><h2>Timeline</h2><div id="timeline">'+r.events.map(log).join('')+'</div></article>'
 if(r.finished)repoChat(id,r,demo)
 const clock=()=>{$('elapsed').textContent=Math.floor((r.finished||Date.now()/1000)-(r.started||r.created))+'s '+($('elapsed').dataset.attempt||'')}
 clock()
 if($('replay'))$('replay').onclick=async()=>location.hash=(await api(path+'/replay',{})).id
 if(!r.finished){
 timer=setInterval(clock,1000)
 $('cancel').onclick=()=>api(path+'/cancel',{})
 if(hosted){
  // Some HTTPS proxies buffer SSE. Poll only while this run is visible.
  let last=r.events.at(-1)?.id||0
  const poll=async()=>{
   if(location.hash!=='#'+id)return
   try{
    const update=await api(path)
    if(location.hash!=='#'+id)return
    if(update.finished){route();return}
    for(const item of update.events){
     if(item.id<=last)continue
     last=item.id
     $('timeline').insertAdjacentHTML('beforeend',log(item))
     if(item.message.startsWith('Repair attempt'))$('elapsed').dataset.attempt=item.message
    }
    $('error').textContent=''
   }catch{
    if(location.hash==='#'+id)$('error').textContent='Reconnecting to the worker…'
   }
   if(location.hash==='#'+id)healthTimer=setTimeout(poll,3000)
  }
  healthTimer=setTimeout(poll,2000)
  return
 }
 stream=new EventSource('/api/'+path+'/events?after='+(r.events.at(-1)?.id||0))
 stream.onmessage=e=>{
 const item=JSON.parse(e.data)
 $('timeline').insertAdjacentHTML('beforeend',log(item))
 if(item.message.startsWith('Repair attempt'))$('elapsed').dataset.attempt=item.message
}
 stream.addEventListener('complete',route)
 }
}
async function benchmarks(){
 let data=await api('benchmarks')
 if(!data.length){
  $('benchmark').innerHTML='<h1>SWE-bench Lite</h1><article><h2>No benchmark results yet</h2><p>Compare a single model response with a full debugging run on the same Python issues.</p><p>Set a spending limit in <code>BENCHMARK_USD</code> before running a pilot from the project directory.</p><pre>debugagent benchmark --dataset swe-bench-lite --limit 1</pre></article>'
  return
 }
 $('benchmark').innerHTML='<h1>SWE-bench Lite</h1>'+['single','agent'].map(arm=>{
 let seen=new Set(),rs=data.filter(x=>x.arm===arm&&!seen.has(x.task)&&seen.add(x.task)),counts={}
 for(let r of rs)counts[r.status]=(counts[r.status]||0)+1
 return '<article><h2>'+(arm==='agent'?'Debug agent':'Single prompt')+'</h2><div class="summaryStats">'+metric('Resolved',rs.some(x=>x.resolved===null)?'Pending':rate(rs.filter(x=>x.resolved).length,rs.length))+metric('Verified',arm==='single'?'N/A':rate(counts.VERIFIED_FIX||0,rs.length))+metric('Mean USD',mean(rs,'cost'))+metric('Mean seconds',mean(rs,'seconds'))+'</div><p>'+rs.length+' tasks · '+(arm==='agent'?'Verified but unresolved: '+(rs.some(x=>x.resolved===null)?'pending':rs.filter(x=>x.status==='VERIFIED_FIX'&&!x.resolved).length)+' · ':'')+esc(Object.entries(counts).map(x=>x.join(' × ')).join(' · '))+'</p>'+rs.map(x=>'<a class="row" href="#'+x.run+'">'+esc(x.task)+' · '+badge(x.status)+' · '+(x.resolved==null?'Pending':x.resolved?'Resolved':'Unresolved')+'</a>').join('')+'</article>'
 }).join('')
}
function route(){
 $('repoChat')?.remove()
 stream?.close();clearInterval(timer);clearInterval(healthTimer);$('error').textContent=''
 let id=location.hash.slice(1)||'home',section=id==='bench'?'benchmark':id==='home'?'home':'detail'
 for(let s of ['home','benchmark','detail'])$(s).hidden=s!==section
 $('bench').classList.toggle('active',id==='bench');$('runs').classList.toggle('active',id!=='bench')
 if(section==='detail')$('detail').textContent='Loading run…'
 if(section==='home'){repoChat('',{},false);health();healthTimer=setInterval(health,15000);home();timer=setInterval(home,4000)}else if(section==='benchmark')benchmarks();else if(id==='demo'||/^[a-f0-9]{32}$/.test(id))detail(id)
}
window.onhashchange=route;route()

if(location.search==='?auth=failed'){
 $('formError').textContent='OpenRouter connection failed or was cancelled. Try connecting again.'
 history.replaceState(null,'','/')
}

$('url').addEventListener('change',health)
function repoChat(id,r,demo){
 const box=document.createElement('div')
 box.id='repoChat'
 box.innerHTML=`<button class="launcher" aria-expanded="false" aria-controls="chatBox">Ask Trace</button>
 <section id="chatBox" aria-label="Repository chat" hidden>
 <div class="chatHeading"><strong>Ask Trace</strong><button aria-label="Minimize chat">−</button></div>
 <small class="revision"></small>
 <div class="messages" role="log" aria-live="polite"></div>
 <div class="suggestions"><button>Summarize tests</button><button>Show the patch</button></div>
 <form><textarea rows="2" required maxlength="7000" aria-label="Ask Trace" placeholder="Ask anything, paste code or a GitHub link…"></textarea><button>Send</button></form>
 </section>`
 $(id?'detail':'home').append(box)
 if(!id)box.querySelector('.suggestions').hidden=true
 const panel=box.querySelector('section'),launch=box.querySelector('.launcher'),messages=box.querySelector('.messages'),form=box.querySelector('form'),input=form.querySelector('textarea')
 const key='trace-chat-'+id
 let previous='',busy=false
 box.querySelector('.revision').textContent=demo?'Recorded example':!id?(connected?'OpenRouter · free':'General chat'):(r.sha||'').slice(0,8)+' / '+(connected?'Free model + test results':'Source search + test results')
 function toggle(open){
  launch.hidden=open;panel.hidden=!open;launch.setAttribute('aria-expanded',String(open))
  if(!open)launch.focus()
 }
 launch.onclick=()=>{toggle(true);input.focus()}
 box.querySelector('.chatHeading button').onclick=()=>toggle(false)
 box.onkeydown=e=>{if(e.key==='Escape')toggle(false)}
 function say(who,text){
  const msg=document.createElement('div'),label=document.createElement('small')
  label.textContent=who;msg.append(label,document.createTextNode(text))
  messages.append(msg);messages.scrollTop=messages.scrollHeight
  return msg
 }
 say('Trace',demo?'Ask about the example patch or test results.':connected?'Ask anything, paste code or share a public GitHub link. Selected context goes to OpenRouter.':'Connect OpenRouter for free AI answers. Never paste secrets.')
 async function send(question){
  if(busy||!question)return
  busy=true
  box.querySelectorAll('form button,.suggestions button').forEach(b=>b.disabled=true)
  say('You',question)
  const waiting=say('Trace','Thinking…');waiting.classList.add('pending')
  try{
   let result
   if(demo){
    const patch=/patch|fix|change|code/i.test(question)
    result={via:'Recorded demo',answer:patch?r.evidence['fix.patch']:'The regression test failed because double(2) returned 2. It passed after the fix. This example supports test and patch questions only.'}
   }else result=await api(id?'runs/'+id+'/chat':'chat',{question,previous})
   waiting.remove();say(result.via,result.answer)
   previous=(previous+'\nUser: '+question+'\nTrace: '+result.answer).slice(-4500)
  }catch(e){waiting.remove();say('Trace',message(e))}
  finally{busy=false;box.querySelectorAll('form button,.suggestions button').forEach(b=>b.disabled=false)}
 }
 input.onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();form.requestSubmit()}}
 form.onsubmit=e=>{e.preventDefault();if(!busy){send(input.value.trim());input.value=''}}
 box.querySelectorAll('.suggestions button').forEach(b=>b.onclick=()=>send(b.textContent))
 if(id&&!sessionStorage.getItem(key)){toggle(true);sessionStorage.setItem(key,'seen')}
}
