'use strict';
const $=s=>document.querySelector(s), all=s=>[...document.querySelectorAll(s)];
const text=(id,v)=>{const el=document.getElementById(id);if(el.textContent!==String(v))el.textContent=v};
const names={github:'GitHub 服务状态',requests:'Requests 版本',device:'设备',demo:'离线演示'};
const states={none:'服务正常',minor:'轻微故障',major:'重大故障',critical:'严重故障',maintenance:'维护中'};
const errors={'NO MODEM':'黑板无应答','NO SIM':'未识别 SIM 卡','NO LTE':'未注册 4G 网络','NO DATA':'数据连接失败','NO CLOCK':'模组时钟未就绪','CA FAIL':'证书读取失败','SSL CFG':'TLS 配置失败','HTTPS FAIL':'HTTPS 请求失败','BAD JSON':'返回内容无法识别','GET TIMEOUT':'请求超时','HTTP STATUS':'服务返回异常'};
const label=v=>Object.hasOwn(errors,v)?errors[v]:v;
const pad=n=>String(n).padStart(2,'0');
function fmt(at,day=false){
 if(!at)return '—';
 const d=new Date(at*1000);
 return (day?pad(d.getMonth()+1)+'/'+pad(d.getDate())+' ':'')+[d.getHours(),d.getMinutes(),d.getSeconds()].map(pad).join(':')
}
let data=null,filter='all',loading=false,sending=false,current='',locked=false,lastList='',msgTimer,lastUpdate=0,offline=false;
function toast(msg){
 clearTimeout(msgTimer);
 text('toast',msg);$('#toast').hidden=false;
 msgTimer=setTimeout(()=>$('#toast').hidden=true,3300)
}
async function api(path,body){
 const res=await fetch('/api/'+path,{cache:'no-store',signal:AbortSignal.timeout(7000),...(body?{method:'POST',headers:{'Content-Type':'application/json','X-PW':'1'},body:JSON.stringify(body)}:{})});
 const json=await res.json();
 if(!res.ok)throw Object.assign(new Error(json.error||'操作未完成'),{status:res.status});
 return json
}
function navigate(){
 const hash=location.hash.slice(1);
 const id=['logs','device'].includes(hash)||(hash==='tickets'&&data?.local)||(hash==='plugins'&&window.workspaceDesk?.active)?hash:'desk';
 for(const a of all('nav a')){
  const active=a.hash==='#'+id;
  if(active){a.setAttribute('aria-current','page');document.title='口袋打工人 · '+a.textContent.trim()}
  else a.removeAttribute('aria-current');
  $(a.hash).hidden=!active
 }
 window.workspaceDesk?.route(id);
 window.ticketDesk?.route();
 window.scrollTo(0,0)
}
window.addEventListener('hashchange',navigate);navigate();
function entry(e,day){
 const row=document.createElement('div');row.className='event'+(e.ok===false?' failed':'');
 const icon=e.ok===true?'ok':e.ok===false?'close':e.job==='device'?'cpu':'play';
 row.innerHTML='<svg aria-hidden="true" class="'+(e.ok===true?'success':e.ok===false?'failure':'')+'"><use href="#'+icon+'"/></svg><b></b><span></span><time></time>';
 row.querySelector('b').textContent=names[e.job]||'设备';
 row.querySelector('span').textContent=e.ok===false?label(e.value):e.job==='github'?(states[e.value]||e.value):e.job==='requests'?'最新版本 '+e.value:e.value;
 row.querySelector('time').textContent=fmt(e.at,day);return row
}
function logs(){
 if(!data)return;
 const key=filter+JSON.stringify(data.events);if(lastList===key)return;lastList=key;
 const filtered=data.events.filter(e=>filter==='all'||e.job===filter||(filter==='device'&&e.job==='demo')||(filter==='fail'&&e.ok===false));
 for(const [id,events] of [['latest',data.events.slice(0,5)],['all',filtered]]){
   const el=$('#'+id);el.replaceChildren(...events.map(e=>entry(e,id==='all')));
   if(!events.length){
     const p=document.createElement('p');p.className='empty';
     p.textContent=filter==='fail'&&id==='all'?'暂无失败记录':id==='all'&&filter!=='all'?'暂无此类记录':'等待设备上报第一条记录';
     el.append(p)
   }
 }
}
for(const btn of all('[data-filter]'))btn.onclick=()=>{
 filter=btn.dataset.filter;for(const it of all('[data-filter]'))it.setAttribute('aria-pressed',String(it===btn));logs()
};
function timer(){
 if(!data)return;
 let secs=Math.floor((data.ms+(data.connected?Math.max(0,performance.now()-lastUpdate):0))/1000);
 text('uptime',data.lastSeen?[Math.floor(secs/3600),Math.floor(secs/60)%60,secs%60].map(pad).join(':'):'--:--:--');
}
setInterval(timer,1000);
let voiceKey='';
function renderVoice(){
 const v=data.local&&data.voice, box=$('#voice');
 box.hidden=!v;
 if(!v)return;
 const stage=offline||!data.connected?'waiting':v.stage;
 const active=stage==='listen'||stage==='processing';
 const recordingPad=active&&v.source==='PAD';
 const busy=(data.busy||data.demo)&&!active;
 const title={ready:'按住蓝色 B1 说话',listen:'正在听，松开 B1 即可',processing:'正在本机处理',waiting:'等待语音连接',loading:'正在加载语音模型',error:'语音暂不可用'};
 const hint={ready:'蓝灯常亮后，对着黑板说「十分钟后提醒我喝水」',listen:'对着移远黑板说话，最长 10 秒。',processing:'收音已结束，请稍候。',waiting:'请将白板和移远黑板都接到这台 Mac。',loading:'首次加载需要几秒钟。'};
 box.dataset.mode=stage;
 text('voiceStatus',recordingPad?'压力片正在使用麦克风':busy&&stage==='ready'?'语音稍后可用':title[stage]);
 text('voiceHint',recordingPad?'结束录音并完成识别后即可使用蓝键。':v.issue||(busy&&stage==='ready'?(data.demo?'请先结束演示。':'请等本次检查结束。'):hint[stage]||'请检查两块板的连接。'));
 const reply=v.source==='PAD'||data.chat&&v.reply?.startsWith('已交给')?'':v.reply;
 $('#voiceReply').hidden=!reply||active;
 text('voiceReply',reply?'小移 · '+reply:'');
 const key=JSON.stringify(v.items);
 if(key===voiceKey)return;
 voiceKey=key;
 const list=$('#voiceReminders');
 list.hidden=!v.items.length;
 const count=v.items.filter(r=>r.state==='pending').length;
 list.querySelector('summary').textContent='语音提醒 · '+count+' 条待办';
 const items=v.items.map(r=>{
   const li=document.createElement('li'), meta=document.createElement('span'), btn=document.createElement('button');
   const at=new Date((r.at+28800)*1000).toISOString().slice(5,19).replace('T',' ');
   const status={pending:'待提醒',sent:'已请求通知',failed:'通知未确认',missed:'已错过'};
   meta.textContent=r.title+' · '+at+'（北京时间） · '+status[r.state];
   btn.textContent=r.state==='pending'?'取消提醒':'移除';
   btn.setAttribute('aria-label',btn.textContent+'「'+r.title+'」');
   btn.onclick=async()=>{
     if(!window.confirm('从本机移除「'+r.title+'」？'))return;
     btn.disabled=true;
     try{await api('voice/cancel',{id:r.id});await refresh()}
     catch(e){toast('未能移除，请刷新后再试。')}
     finally{btn.disabled=false}
   };
   li.append(meta,btn);return li
 });
 list.querySelector('ul').replaceChildren(...items)
}
const roomStates={todo:'待办',doing:'进行中',submitted:'待验收',approved:'已验收',blocked:'卡住',rejected:'已退回'};
let roomKey='';
function textNode(tag,label){
 const el=document.createElement(tag);
 el.textContent=label;
 return el
}
function roomTask(t){
 const li=document.createElement('li');
 const status=Object.hasOwn(roomStates,t.status)?roomStates[t.status]:'未知状态';
 const progress=t.status==='doing'&&Number.isFinite(t.progress)?' · '+t.progress+'%':'';
 li.dataset.status=t.status;
 li.append(textNode('strong',status+progress),textNode('span',t.title),textNode('small',t.assignee||'待认领'));
 if(t.result)li.append(textNode('p',t.result));
 return li
}
function renderRoom(){
 const r=data?.local&&data.room, box=$('#room'), toggle=$('#roomToggle'), detail=$('#roomDetail');
 const connected=!!(r?.connected&&!offline), open=connected&&!detail.hidden;
 box.hidden=!r;
 toggle.hidden=!connected;
 toggle.setAttribute('aria-expanded',String(open));
 detail.hidden=!open;
 $('#roomCounts').hidden=!connected;
 box.dataset.mood=!connected?'missing':!r.online?'rest':r.doing?'work':'awake';
 text('roomPresence',!connected?'未连接':r.total?r.online+' / '+r.total+' 在线':'还没有成员');
 for(const k of ['Todo','Doing','Review','Blocked','Done']){
   const count=connected?r[k.toLowerCase()]:null;
   text('room'+k,count??'—');
   $('#room'+k).classList.toggle('zero',!count)
 }
 const ready=connected&&data.connected&&!data.busy&&!data.demo;
 const voice=ready&&data.voice?.stage==='ready', pad=!data.workspace&&ready&&r.hardware&&data.padReady&&!['listen','processing'].includes(data.voice?.stage);
 let hint;
 if(!connected)hint=offline?'等待网页服务重新连接':r?.issue||'暂时读不到房间数据';
 else if(voice){
   hint='按住 B1 说「汇报进度」';
   if(r.mode==='dispatch'&&r.worker){
     hint+='或「派任务，…」';
     if(pad)hint+='。连按两下压力片，听进度'
   }else if(pad)hint+='，或连按两下压力片'
 }else if(pad)hint='连按两下压力片，听进度';
 else hint=!r.total?'等待 AI 加入':r.online?'已读取本机房间':'AI 成员正在休息';
 text('roomHint',hint);
 // Only materialize private text while the local user is reading the list.
 const members=open?r.members||[]:[], tasks=open?r.tasks||[]:[];
 const total=open?r.todo+r.doing+r.review+r.blocked+r.done:0;
 text('roomName',open?'房间 · '+r.name+(r.mode==='observe'?' · 只读':''):'');
 text('roomUpdated',open?[total>tasks.length?'显示 '+tasks.length+' / '+total+' 项':'',r.updated?'同步于 '+fmt(r.updated):''].filter(Boolean).join(' · '):'');
 const key=open?JSON.stringify([members,tasks]):'';
 if(roomKey===key)return;
 roomKey=key;
 $('#roomMembers').replaceChildren(...members.map(m=>{
   const role=m.role==='supervisor'?'主管':'员工';
   const li=textNode('li',m.name+' · '+role+' · '+(m.online?'在线':'离线'));
   li.classList.toggle('present',!!m.online);
   return li
 }));
 $('#roomTasks').replaceChildren(...tasks.map(roomTask));
 $('#roomEmpty').hidden=!open||!!tasks.length
}
$('#roomToggle').onclick=()=>{
 const detail=$('#roomDetail');
 detail.hidden=!detail.hidden;
 renderRoom()
};
// The device is the only input. This view reads the existing state feed.
let transcriptKey='', chatResetState='';
function chatLine(who,content){
 const line=document.createElement('p');
 line.append(textNode('b',who),textNode('span',content));
 return line
}
function chatTurn(model,turn){
 const pair=document.createElement('div');
 pair.className='chat-turn';
 pair.append(chatLine('你',turn.question));
 if(turn.answer)pair.append(chatLine(model,turn.answer));
 return pair
}
function chatLead(c,on){
 const v=data.voice||{}, active=v.stage==='listen'||v.stage==='processing';
 const enabled=c.provider!=='off', ready=enabled&&c.ready;
 const checking=c.issue==='正在检查本机模型。';
 const identity=enabled&&c.name?c.name:'对话模型';
 const connection=offline?'状态未知':checking?'检查中':!enabled?'已关闭':!ready?(/未登录/.test(c.issue)?'未登录':'不可用'):'已就绪';
 text('chatModel',identity);text('chatConnection',connection);
 const lead=$('#chatLead');
 lead.dataset.ready=String(ready&&!offline);
 let title='', hint='等白板蓝灯常亮，对着移远黑板说话，松开后听回答。';
 if(offline){
   title='等待重新连接';hint='服务恢复后可继续对话。'
 }else if(on&&active){
   title=v.source==='PAD'?'压力片正在使用麦克风':v.stage==='listen'?'我在听，松开 B1 发送':'正在识别语音';
   hint=v.source==='PAD'?'结束录音并完成识别后即可使用蓝键。':v.stage==='listen'?'对着移远黑板说话，最长 10 秒。':'录音在这台电脑上转写。'
 }else if(c.stage==='thinking'){
   title='正在思考';hint='回答准备好后，这台 Mac 会读给你听。'
 }else if(!data.voice){
   title='等待语音连接';hint='请检查白板和移远黑板的连接。'
 }else if(!on||v.stage!=='ready'||data.demo||data.busy){
   title=$('#voiceStatus').textContent||'等待语音连接';
   hint=$('#voiceHint').textContent||'请连接白板和移远黑板。'
 }else if(checking){
   title='正在检查本机模型';hint='连接后，按住蓝色 B1 就能提问。'
 }else if(!ready){
   title=enabled?'模型暂不可用':'语音对话已关闭';
   hint='本机提醒仍可用。按住蓝色 B1 说「十分钟后提醒我喝水」。'
 }else if(c.stage==='answered'){
   hint='已回答。继续追问，或说「再说一遍」重听回答。'
 }else if(c.stage==='error'){
   hint='这次没有收到回答，请检查下方提示后再试。'
 }
 $('#chatReady').hidden=!!title;
 $('#chatStage').hidden=!title;
 text('chatStage',title);
 text('chatHint',hint);
 const thinking=!offline&&c.stage==='thinking', speaking=on&&active;
 lead.dataset.active=String(speaking||thinking);
 $('#chatWave').toggleAttribute('hidden',!!title&&!speaking&&!thinking);
 if(on&&(speaking||thinking))$('#studio').dataset.mood='work';
}
function renderChat(){
 const c=!locked&&data?.local&&data.chat;
 const chat=$('#chat'), voice=$('#voice'), stats=$('#deviceStats');
 if(!c&&chat.hidden)return;
 if(!!c===chat.hidden){
   chat.hidden=$('#chatLead').hidden=$('#statsDock').hidden=!c;
   $('.greeting').hidden=!!c;
   $('#desk').classList.toggle('chatting',!!c);
   if(c){$('#statsDock').append(stats);$('#chatVoice').append(voice)}
   else{
     $('.greeting').append(stats);$('#chat').after(voice);
     $('#chatHistory').open=$('#chatModels').open=false;
     $('#chatLatest').replaceChildren();$('#chatHistory div').replaceChildren();
     for(const id of ['chatModel','chatConnection','chatPrivacy','chatIssue','chatHint','chatStage','chatTitle'])text(id,'');
     $('#chatHistory summary').textContent='';
     if(locked||!data?.local){
       text('voiceReply','');$('#voiceReminders ul').replaceChildren();
       voiceKey=''
     }
     transcriptKey='';
     return
   }
 }
 const on=data.connected&&!offline, turns=c.turns||[], pending=c.pending||'';
 const enabled=c.provider!=='off', ready=enabled&&c.ready, model=c.name||'当前模型';
 chatLead(c,on);
 const v=data.voice||{};
 if(!v.items?.length)$('#voiceReminders').hidden=true;
 const error=c.issue==='正在检查本机模型。'?'':c.issue||(!ready&&enabled?'请检查这台 Mac 上的模型配置。':'');
 const issue=[error,v.stage==='ready'&&v.issue].filter(Boolean).join(' ');
 $('#chatIssue').hidden=!issue;text('chatIssue',issue);
 $('#chatReset').disabled=!!chatResetState||offline||!Number.isSafeInteger(c.revision)||c.revision<0||
   !(turns.length||pending||c.stage==='thinking'||c.stage==='error');
 const current=turns.length+(pending?1:0);
 text('chatTitle',!current?(ready?'试试连续提问':'本机语音'):'最近对话 · '+current+' 轮');
 $('#chatExamples').hidden=!!current||!ready;
 text('chatPrivacy',!ready?'普通问题不会交给模型。':'录音仅在本机转写。普通问题和最近对话的文字会发给 '+model+'。');
 const key=JSON.stringify([model,turns,pending,c.stage]);
 if(key===transcriptKey)return;
 transcriptKey=key;
 const last=pending?{question:pending}:turns.at(-1);
 const older=pending?turns:turns.slice(0,-1);
 $('#chatLatest').replaceChildren(...(last?[chatTurn(model,last)]:[]));
 const history=$('#chatHistory');
 history.hidden=!older.length;
 if(history.hidden)history.open=false;
 history.querySelector('summary').textContent='此前 '+older.length+' 轮';
 history.querySelector('div').replaceChildren(...older.map(turn=>chatTurn(model,turn)))
}
$('#chatReset').onclick=async()=>{
 if(!data?.local||!data.chat||locked||offline||chatResetState||$('#chatReset').disabled)return;
 const revision=data.chat.revision;
 chatResetState='sending';$('#chatReset').disabled=true;
 try{
   const result=await api('chat/reset',{revision});
   if(!result.ok)throw new Error();
   $('#chatHistory').open=false;
   toast('已开始新对话')
 }catch(e){
   toast(e.status===409?'对话已更新，请查看后再试。':'未能确认新对话，请查看最新对话后再试。')
 }finally{
   chatResetState='syncing';
   await refresh()
 }
};
// Older boards and paired phones retain the original console and never request notes.
let workspaceLoading=false;
function syncWorkspace(){
 if(window.workspaceDesk){window.workspaceDesk.sync();return}
 if(workspaceLoading||!data?.local||!data.workspace||locked)return;
 workspaceLoading=true;
 const style=document.createElement('link'),script=document.createElement('script');
 style.rel='stylesheet';style.href='/workspace.css';
 script.src='/workspace.js';
 script.onload=()=>window.workspaceDesk?.sync();
 script.onerror=style.onerror=()=>toast('工作台加载失败，请刷新页面。');
 document.head.append(style,script)
}
function render(){
 renderRoom();
 renderVoice();
 window.ticketDesk?.sync();
 renderWechat();
 const d=data, on=d.connected&&!offline, demo=d.demo&&on, busy=d.busy&&on;
 const pending=(d.pending&1)+((d.pending>>1)&1);
 const failures=Object.values(d.jobs).some(j=>j.ok===false);
 const recentlyChecked=Object.values(d.jobs).some(j=>j.at);
 const fault=failures||d.status&&d.status!=='none';
 const wait=on&&!busy&&!demo&&d.pending;
 $('#share').hidden=!d.local; $('#share').setAttribute('aria-label','手机访问');
 $('#link').classList.toggle('online',on);$('#link span').textContent=offline?'服务离线':on?'设备在线':'设备离线';
 text('greeting',!on?'小移暂时离线':d.voice?.stage==='listen'?'小移正在听':d.voice?.stage==='processing'?'小移正在处理':demo?'正在演示提醒':d.wechat?.state==='sending'?'小移正在发消息':busy?'小移正在检查':pending?'小移有新提醒':fault?'小移发现异常':'小移正在值班');
 $('#studio').dataset.mood=!on?'offline':demo?'demo':busy?'work':pending||fault?'warn':'idle';
 renderChat();
 text('upLabel',on?'本次已运行':'上次运行时长');timer();
 text('live',d.lastSeen?d.live:'—');text('fail',d.lastSeen?d.fail:'—');text('unread',d.lastSeen?pending:'—');
 let note='';
 if(!on)note=offline?'网页服务连接中断，正在重连。请确认电脑上的服务仍在运行。':(d.issue||'设备已断开')+'。'+(d.lastSeen?'当前显示上次收到的数据。':'请检查白板的 USB 连接。');
 else if(demo)note='离线演示中，白板正在模拟版本更新。下方保留真实检查结果。';
 else if(pending)note=(d.pending&1?'GitHub 服务状态有变化':'Requests 有新版本')+'，确认后将同步清除白板上的这条提醒。';
 $('#notice').hidden=!note;text('noticeText',note);$('#ack').hidden=!wait;$('#ack').disabled=sending;
 const demoBtn=$('#demo');demoBtn.dataset.action=demo?'home':'demo';
 demoBtn.querySelector('span').textContent=demo?'结束演示':'演示提醒';
 demoBtn.querySelector('use').setAttribute('href',demo?'#stop':'#play');
 demoBtn.disabled=!on||busy||sending||(!demo&&!!pending);
 for(const job of ['github','requests']){
   const card=$('#'+job), j=d.jobs[job], result=card.querySelector('.result'), ok=j.ok, gh=job==='github';
   const value=gh?states[d.status]:d.release;
   result.className='result '+(!on?'':ok===false?'error':gh&&value&&d.status!=='none'?'warn':value?'good':'');
   result.querySelector('strong').textContent=ok===false?label(j.error):value||'等待检查';
   result.querySelector('small').textContent=ok===false&&value?'上次成功 · '+value:!on&&value?'上次记录':!gh&&value?'最新版本':'';
   card.querySelector('.job-foot > span').textContent=j.at?'上次检查 '+fmt(j.at):value?'来自设备存档':'等待首次检查';
   const btn=card.querySelector('button');
   const active=(busy||sending)&&current===job;
   const left=j.at&&on?Math.max(0,Math.ceil((j.error?.startsWith('HTTP ')?3600:15)-(d.now-j.at))):0;
   btn.disabled=!on||sending||busy||demo||!!pending||!!left;
   btn.querySelector('span').textContent=active?'检查中':left?(left<60?left+' 秒后':'稍后再试'):'立即检查';
   btn.classList.toggle('checking',active);
 }
 text('received',d.lastSeen?'上次收到白板数据 '+fmt(d.lastSeen,true):'尚未收到设备数据');
 text('usb',on?'已连接':'已断开');text('oled',!on?'—':d.oled?'已连接 · 0x3C':'未连接');
 text('page',!on?'—':demo?'离线演示':['值班台','GitHub 服务状态','Requests 版本','交班统计'][d.page]);
 text('pad',!on?'—':d.padReady?d.pad:'校准中');
 const last=Object.values(d.jobs).sort((a,b)=>b.at-a.at)[0];
 text('lte',busy?'正在请求':!recentlyChecked?'本次连接尚无记录':(last.ok?'成功':label(last.error))+' · '+fmt(last.at));
 text('gh',states[d.status]||'—');text('ver',d.release||'—');logs();syncWorkspace();
}
function lockUI(){
 locked=true;renderChat();window.workspaceDesk?.sync();document.body.classList.add('locked');$('#console').hidden=true;$('#access').hidden=false;
}
async function refresh(){
 if(loading||locked)return;
 loading=true;
 const syncing=chatResetState==='syncing';
 try{
   const d=await api('state');
   // An older in-flight poll must not restore the conversation after a reset.
   if(!syncing&&chatResetState==='syncing')return;
   if(syncing)chatResetState='';
   offline=false;
   if(current && !d.busy && d.jobs[current]?.at && d.jobs[current]?.at!==data?.jobs[current]?.at){
     const j=d.jobs[current];
     toast(names[current]+(j.ok?'检查完成':'检查失败 · '+label(j.error)));current=''
   }
   if(data?.lastSeen!==d.lastSeen||data?.connected!==d.connected){
     lastUpdate=performance.now()-Math.max(0,Math.min(12,d.now-d.lastSeen))*1000;
   }
   data=d;
   $('#console').hidden=false;$('#access').hidden=true;
   document.body.classList.remove('locked');render();
 }catch(e){
   if(e.status===401)lockUI();
   else{
     offline=true;
     if(data){data.connected=false;render()}
     else{$('#console').hidden=false;$('#notice').hidden=false;text('noticeText','暂时无法连接网页服务，正在重试。');for(const b of all('[data-action]'))b.disabled=true}
   }
 }finally{
   loading=false;
   if(!syncing&&chatResetState==='syncing')void refresh()
 }
}
async function action(name){
 if(sending||!data?.connected||offline)return;
 sending=true;
 current=['github','requests'].includes(name)?name:'';
 render();
 try{
   await api('action',{name});
   toast(({ack:'已确认一条提醒',home:'已退出演示',demo:'请看白板上的模拟提醒'})[name]||'已让小移开始检查');
 }catch(e){current='';toast(e.status?e.message:'没有收到确认，请查看设备状态后再试')}
 finally{sending=false;await refresh()}
}
for(const b of all('[data-action]'))b.onclick=()=>action(b.dataset.action);
// This is a local configuration surface. No token goes into URLs, saved
// settings, console events or the LAN state. Only the device submits messages.
const wxDialog=$('#wx'), wxInput=$('#wxToken');
let wxSending=false;
const wxFailures={
 network:'未能连接推送服务，请检查黑板、4G 信号和证书配置。',
 invalid:'无法识别推送结果，请先查看微信和 PushPlus 的消息记录。',
 unknown:'没有收到完整回执。请先查看微信，避免重复发送。'
};
function renderWechat(){
 const d=data, w=d?.wechat||{}, open=$('#wxOpen');
 open.hidden=!d?.local;
 if(open.hidden){if(wxDialog.open)wxDialog.close();return}
 const s=d.connected&&!offline?w.state||'unsupported':'offline';
 const off=s==='off', ready=s==='ready', wait=s==='wait', on=s==='on', posting=s==='sending';
 const trouble=(ready||on)&&w.result!=='accepted'&&w.result!=='none';
 open.classList.toggle('active',on&&!trouble);
 open.classList.toggle('warning',trouble);
 open.querySelector('span').textContent=trouble?'微信异常':on?'微信已开':posting?'发送中…':'微信提醒';
 if(!wxDialog.open)return;
 const titles={off:'用微信 ClawBot 接收小移发来的消息。',ready:'白板已保存令牌，变化提醒尚未开启。',sending:'正在通过 4G 提交消息…',wait:'PushPlus 已受理测试消息，请在微信里查收。',on:'变化提醒已开启。关闭网页后，白板仍会独立发送。',unsupported:'尚未收到白板的微信状态，请稍候。',offline:'白板已离线，请检查 USB 连接。'};
 text('wxIntro',titles[s]);
 $('#wxSetup').hidden=!off;
 $('#wxPreview').hidden=!ready;
 $('#wxActive').hidden=!on&&!wait;
 if(!off&&s!=='unsupported')wxInput.value='';
 let msg='';
 if(trouble){
  const reasons={900:'账号受限，已停止推送。请先到 PushPlus 处理，再清除并重新填写令牌。',903:'令牌无效，请清除后填写正确的消息令牌。',905:'PushPlus 要求实名认证，请在平台处理后重试。'};
  msg=w.result==='http'?'推送服务返回 HTTP '+w.code+'，请查看消息记录。':
    w.result==='rejected'?reasons[w.code]||'PushPlus 未受理，返回码 '+w.code+'。请检查令牌和渠道激活状态。':wxFailures[w.result];
 }else if(wait)msg='在微信收到后再开启。未收到时，请先检查渠道是否已激活。';
 else if(on&&w.result==='accepted')msg='最近一次提交已受理，送达以微信为准。';
 if(!posting&&d.busy)msg='设备正在巡检，请稍候。';
 else if(!posting&&d.demo)msg='请先结束离线演示，演示期间不发送消息。';
 text('wxStatus',msg||'');
 $('#wxStatus').classList.toggle('warn',trouble);
 const blocked=wxSending||sending||!!d.busy||posting;
 const visible={set:off,test:(ready||wait)&&w.code!==900,enable:wait,disable:on,clear:ready||wait||on};
 for(const el of all('[data-wx]')){
  const action=el.dataset.wx;
  el.hidden=!visible[action];
  el.disabled=blocked||!visible[action]||(action==='set'&&!wxInput.value.trim())||(d.demo&&['enable','test'].includes(action));
  if(action==='test'){
   el.classList.toggle('primary',!wait);
   el.textContent=wait?'重新发送测试':'发送测试'
  }
 }
}
$('#wxOpen').onclick=()=>{
 if(!data?.local)return;
 text('wxError','');wxDialog.showModal();renderWechat();
};
$('#wxClose').onclick=()=>wxDialog.close();
wxDialog.addEventListener('close',()=>{wxInput.value='';text('wxError','')});
wxDialog.addEventListener('click',e=>{if(e.target===wxDialog)wxDialog.close()});
wxInput.oninput=()=>{text('wxError','');renderWechat()};
async function wxAction(action){
 if(wxSending||sending||!data?.local||!data.connected||offline)return;
 const body={action};
 if(action==='set'){
  const value=wxInput.value.trim();
  if(!/^[a-zA-Z0-9_-]{16,48}$/.test(value)){
   text('wxError','请粘贴完整的消息令牌，应为 16 至 48 位字母、数字、下划线或短横线。');
   wxInput.focus();return
  }
  body.token=value;wxInput.value=''
 }
 wxSending=true;text('wxError','');renderWechat();
 try{
  await api('wechat',body);
 }catch(e){
  text('wxError',e.status?e.message:'未收到白板确认，请先检查微信和当前状态。')
 }finally{
  delete body.token;
  // A poll already in progress may carry the screen from before the ACK.
  while(loading)await new Promise(done=>setTimeout(done,40));
  await refresh();wxSending=false;renderWechat()
 }
}
// The next action can occupy the same screen position after an ACK.
// Never let a double-click on Save also dispatch a test or opt into alerts.
for(const b of all('[data-wx]'))b.onclick=e=>{
 if(e.detail<2)wxAction(b.dataset.wx)
};

const dialog=$('#pair');
let expireTimer;
dialog.addEventListener('close',()=>clearTimeout(expireTimer));
$('#share').onclick=async()=>{
 $('#pairDetails').hidden=true;text('pairInfo','正在获取连接码…');dialog.showModal();
 try{
  const p=await api('pairing');if(!p.url){text('pairInfo','电脑未连上局域网。请连接 Wi-Fi 后重启网页服务。');return}
  text('pairInfo',data.workspace?'连接同一个 Wi-Fi 后，扫码查看设备状态。语音笔记和讨论仅在这台 Mac 上显示。':'手机和电脑连接同一个 Wi-Fi 后，扫码打开值班台。');
  text('url',p.url);text('code',p.pin);
  const qr=new Image();
  qr.id='qr';qr.alt='本机值班台配对二维码';
  qr.onerror=()=>{qr.hidden=true;text('pairInfo','请用手机打开下方地址，输入六位连接码。')};
  qr.src='/api/qr?t='+Date.now();
  $('#qrSlot').replaceChildren(qr);
  $('#pairDetails').hidden=false;
  clearTimeout(expireTimer);
  expireTimer=setTimeout(()=>{$('#pairDetails').hidden=true;text('pairInfo','连接码已过期。关闭后重新打开即可获取新码。')},Math.max(1,p.ttl)*1000);
 }catch(e){text('pairInfo','无法获取连接码，请重试。')}
};
$('#closePair').onclick=()=>dialog.close();
dialog.addEventListener('click',e=>{if(e.target===dialog)dialog.close()});
$('#copy').onclick=async()=>{
 try{await navigator.clipboard.writeText($('#url').textContent);text('pairInfo','网址已复制。手机打开后输入下方连接码。')}
 catch{const r=document.createRange();r.selectNodeContents($('#url'));window.getSelection().removeAllRanges();window.getSelection().addRange(r);text('pairInfo','请复制下方网址。')}
};
async function pair(code){
 try{
  await api('pair',{code});locked=false;text('pairError','');$('#pin').value='';await refresh();
 }catch(e){lockUI();text('pairError',e.status?e.message:'电脑连接失败，请检查 Wi-Fi。')}
}
$('#access form').onsubmit=e=>{e.preventDefault();pair($('#pin').value.trim())};
const secret=new URLSearchParams(location.hash.slice(1)).get('pair');
if(secret){history.replaceState(null,'',location.pathname);lockUI();pair(secret)}else refresh();
setInterval(()=>{if(!document.hidden)refresh()},1300);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh()});
