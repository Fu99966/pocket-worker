'use strict';
// Keep the ticket clock independent of board uptime, USB connectivity and
// browser time zone. /api/tickets is never requested on a paired phone.
window.ticketDesk=(()=>{
 const panel=$('#tickets'), nav=$('#ticketNav'), form=$('#ticketForm'), remove=$('#ticketConfirm');
 const editor=$('#ticketEditor'), list=$('#ticketList'), banner=$('#ticketBanner');
 const date=$('#ticketDate'), time=$('#ticketTime'), name=$('#ticketTitle'), link=$('#ticketUrl'), lead=$('#ticketLead');
 const query=$('#ticketQuery'), find=$('#ticketFind'), results=$('#ticketResults'), explore=$('#ticketExplore');
 let upcoming=[], found=null, findNote='', searching=false, findSeq=0, folded=null, previewKey='';
 let local=false, available=false, saving=false, loadingTickets=false, generation=0, lastKey='', delta=0;
 let editing=null, deleting=null, entries=[], nodes=[], nextPoll=0;
 const now=()=>Math.floor((Date.now()+delta)/1000);
 const stamp=at=>new Date((at+28800)*1000).toISOString().slice(0,16);
 const label=at=>stamp(at).replace('T',' ').replace('-',' 年 ').replace('-',' 月 ').replace(/(\d\d) (\d\d):/,'$1 日 $2:');
 const done=s=>['sent','failed','missed'].includes(s);
 const unread=r=>!r.read&&(done(r.early)||done(r.sale));
 const set=(el,val)=>{if(el.textContent!==val)el.textContent=val};
 function message(el,val){el.hidden=!val;set(el,val)}
 function countdown(seconds){
  if(seconds<=0)return '开售时间已到';
  const day=Math.floor(seconds/86400),h=Math.floor(seconds/3600)%24,m=Math.floor(seconds/60)%60;
  return (day?day+'天 ':'')+[h,m,seconds%60].map(pad).join(':')
 }
 function fact(r){
  if(r.sale==='missed')return '已错过提醒时间，请前往平台查看。';
  if(r.sale==='failed')return '系统通知未确认，请直接查看购票页。';
  if(r.sale==='sent')return '已请求 Mac 发送开售通知';
  if(r.early==='failed')return '提前通知未确认，开售时仍会提醒';
  if(r.early==='sent')return '已请求提前通知，开售时再提醒';
  if(r.early==='skipped'||r.early==='missed')return '提前提醒时间已过，仅在开售时提醒';
  return r.lead?'提前 '+r.lead+' 分钟和开售时提醒':'仅在开售时提醒'
 }
 function drawClocks(){
  const ts=now();
  for(const {r,clock,stub} of nodes){
   const left=r.at-ts;
   set(clock,countdown(left));
   stub.classList.toggle('due',left<=0);
   set(stub.firstElementChild,left<=0?'请以官方页面为准':'距开售');
  }
  const alerts=entries.filter(unread);
  const next=entries.find(r=>r.at>ts);
  const current=alerts[0]||next;
  banner.hidden=!local||!current||!panel.hidden;
  if(!banner.hidden){
   banner.classList.toggle('due',!!alerts.length);
   let prefix=alerts.length>1?alerts.length+' 条未读提醒 · ':current.platform+' · ';
   const timing=current.at<=ts?'开售时间已到':'距开售 '+countdown(current.at-ts);
   // Announce the transition only, never the ticking seconds.
   set(banner.querySelector('span'),prefix+current.title+' · '+(alerts.length?fact(current):timing));
  }
  nav.classList.toggle('has-alert',!!alerts.length);
 }
 function makeRow(r){
  const el=$('#ticketRow').content.firstElementChild.cloneNode(true);
  const part=q=>el.querySelector(q);
  part('h2').textContent=r.title;
  part('.ticket-stamp b').textContent=r.platform;
  part('time').dateTime=new Date(r.at*1000).toISOString();
  part('time').textContent=label(r.at);
  part('.ticket-fact').textContent=fact(r);
  el.classList.toggle('unread',unread(r));
  const target=part('[data-ticket=open]');
  target.href=r.url;
  target.querySelector('span').textContent='打开'+r.platform;
  target.setAttribute('aria-label','在'+r.platform+'打开「'+r.title+'」购票页（新窗口）');
  const ack=part('[data-ticket=ack]');
  ack.hidden=!unread(r);
  ack.onclick=()=>write({action:'ack',id:r.id});
  part('[data-ticket=edit]').onclick=()=>showForm(r);
  part('[data-ticket=delete]').onclick=()=>{
   deleting=r.id;
   text('ticketRemoveDetail','「'+r.title+'」将从这台 Mac 移除。此操作不会改动平台订单。');
   message($('#ticketRemoveError'),'');
   remove.showModal()
  };
  return {r,el,clock:part('[data-ticket=countdown]'),stub:part('.ticket-stub')}
 }
 function buttons(){
  $('#ticketNew').disabled=!available||saving||entries.length>=30;
  for(const el of results.querySelectorAll('button'))el.disabled=$('#ticketNew').disabled||searching;
  find.disabled=searching||!local;
  set(find,searching?'查询中…':query.value.trim()?'查场次':'更新日历');
  for(const el of all('#tickets .ticket-controls button,#ticketSave,#ticketRemove'))el.disabled=!available||saving;
  for(const el of all('.ticket-dialog .ticket-cancel,.ticket-dialog .ticket-close'))el.disabled=saving
 }
 function apply(s){
  const previous=entries;
  delta=s.now*1000-Date.now();
  entries=s.items;
  available=true;
  const key=JSON.stringify(entries);
  if(key!==lastKey){
   lastKey=key;
   const priority=r=>unread(r)?0:done(r.sale)?2:1;
   const ordered=[...entries].sort((a,b)=>priority(a)-priority(b)||(priority(a)===2?b.at-a.at:a.at-b.at));
   nodes=ordered.map(makeRow);
   list.replaceChildren(...nodes.map(n=>n.el));
   $('#ticketMine').hidden=!entries.length;
   const fresh=entries.find(r=>unread(r)&&!previous.some(p=>p.id===r.id&&unread(p)&&p.sale===r.sale&&p.early===r.early));
   if(fresh)text('ticketAnnouncement',fresh.title+'，'+(done(fresh.sale)?'开售时间已到':'即将开售'));
  }
  message($('#ticketIssue'),s.timerError?'本机计时服务异常，请检查本机文件权限。':entries.length>=30?'已达到 30 条提醒上限，删除旧提醒后可继续添加。':'');
  upcoming=s.upcoming||[];
  const next=JSON.stringify([upcoming,!!entries.length]);
  if(next!==previewKey){
   previewKey=next;
   if(found===null&&!searching)renderResults()
  }
  buttons();drawClocks()
 }
 async function poll(){
  if(!local||loadingTickets||saving)return;
  loadingTickets=true;
  const seq=generation;
  try{
   const snap=await api('tickets');
   if(seq===generation&&local)apply(snap)
  }catch(e){
   if(seq===generation){
    available=false;
    message($('#ticketIssue'),e.status?e.message:'无法连接本机提醒服务。倒计时仅供参考，请检查值班台是否运行。');
    buttons()
   }
  }finally{
   loadingTickets=false;
   nextPoll=Date.now()+3000
  }
 }
 function report(msg,input){
  const el=$(form.open?'#ticketFormError':remove.open?'#ticketRemoveError':'#ticketIssue');
  message(el,msg);
  if(input){
   input.setAttribute('aria-invalid','true');input.setAttribute('aria-describedby','ticketFormError');input.focus()
  }else if(form.open)el.focus()
 }
 function resetError(){
  for(const input of editor.querySelectorAll('[aria-invalid]')){
   input.removeAttribute('aria-invalid');
   if(input===link)input.setAttribute('aria-describedby','ticketLinkNote');
   else input.removeAttribute('aria-describedby')
  }
  message($('#ticketFormError'),'')
 }
 async function write(body){
  if(!local||!available||saving)return;
  generation++;saving=true;buttons();
  try{
   const snap=await api('tickets',body);
   if(!local)return;
   apply(snap);
   if(body.action==='save')resetLookup(true);
   if(body.action==='delete'&&!entries.length&&found===null)resetLookup();
   if(form.open)form.close();
   if(remove.open)remove.close();
   toast(body.action==='save'?'开售提醒已保存到这台 Mac':body.action==='ack'?'已标记为已读':'已删除提醒')
  }catch(e){
   report(e.status?e.message:'没有收到确认，请检查提醒列表后再试。')
  }finally{saving=false;buttons()}
 }
 function valueAt(){
  if(!date.value||!time.value)return NaN;
  return Date.parse(date.value+'T'+time.value.slice(0,5)+':00+08:00')/1000
 }
 function scheduleNote(){
  const at=valueAt();
  text('ticketScheduleNote',at>now()&&at-Number(lead.value)*60<now()?'提前提醒时间已过，将只在开售时提醒。':'仅在本机提醒，不会自动下单。')
 }
 function showForm(row,source=''){
  editing=row?.id||null;
  editor.reset();resetError();
  text('ticketFormTitle',editing?'编辑开售提醒':'新建开售提醒');
  message($('#ticketImport'),source);
  name.value=row?.title||'';link.value=row?.url||'';
  date.min=stamp(now()).slice(0,10);
  date.value=row?.at?stamp(row.at).slice(0,10):row?'':date.min;
  time.value=row?.at?stamp(row.at).slice(11):'';
  lead.value=String(row?.lead??10);
  scheduleNote();form.showModal();
  (source&&name.value?(row.at?lead:date):name).focus()
 }
 function matchRow(row){
  const el=$('#ticketMatch').content.firstElementChild.cloneNode(true);
  const part=q=>el.querySelector(q);
  const official=row.source==='damai', calendar=row.source==='calendar', past=row.at&&row.at<=now();
  const when=row.at?stamp(row.at):'';
  part('.found-sale strong').textContent=when?when.slice(11):'待确认';
  const day=when.slice(0,4)===stamp(now()).slice(0,4)?when.slice(5,10).replace('-','月')+'日':when.slice(0,10);
  part('.found-sale span').textContent=when?day+(past?' · 已过':'开售'):'开售时间';
  el.classList.toggle('past',!!past);
  part('h3').textContent=row.title||'淘票票购票链接';
  const details=[row.show?'演出 '+row.show:'',row.venue,row.price].filter(Boolean).join(' · ');
  message(part('.found-show'),details);
  const anchor=part('a');
  anchor.href=row.url;
  anchor.textContent=calendar?'去大麦搜索 ↗':official?'大麦详情 ↗':'打开淘票票 ↗';
  part('.calendar-source').hidden=!calendar;
  part('.found-source span').textContent=calendar?'待核对':official?
    stamp(row.checked).slice(5).replace('T',' ')+' 采集':'需手动填写';
  const use=part('button');
  use.textContent=past||!row.at?'手动填写':calendar?'核对预告':'设提醒';
  use.setAttribute('aria-label',use.textContent+' '+(row.title||'淘票票'));
  use.onclick=()=>choose(row,use);
  return el
 }
 function renderResults(){
  const rows=found??upcoming;
  const hidden=found===null&&!searching&&!rows.length&&!findNote;
  explore.hidden=hidden;
  $('#ticketEmpty').hidden=!!entries.length||!hidden;
  const closed=found===null&&(folded??!!entries.length)&&!searching;
  results.hidden=closed;
  $('#ticketBack').hidden=found===null&&!searching;
  const fold=$('#ticketFold');
  fold.hidden=found!==null||searching||!rows.length;
  fold.setAttribute('aria-expanded',String(!closed));
  set(fold,closed?'展开':'收起');
  text('ticketFoundHeading',(found===null?'近期开售':'查询结果')+(rows.length?' · '+rows.length+' 场':''));
  message($('#ticketFindNote'),findNote);
  results.replaceChildren(...rows.map(matchRow));
  buttons()
 }
 function resetLookup(collapse=false){
  findSeq++;found=null;searching=false;findNote='';
  query.value='';folded=collapse;renderResults()
 }
 async function choose(row,button){
  if(!local||!available||saving||searching)return;
  const seq=++findSeq;
  let selected=row, note='';
  if(row.source==='damai'){
   searching=true;
   set(button,'核对中…');buttons();
   try{
    const data=await api('tickets/find',{query:row.url});
    if(seq!==findSeq||!local)return;
    selected=data.rows[0];
    if(found)found=found.map(r=>r.url===row.url?selected:r);
    nextPoll=0;
    note=!selected.at?'未找到明确的开售时间，请核对官方公告后填写。':
     selected.at!==row.at?'大麦开售信息有变化，已按最新详情更新，请核对。':'已读取大麦详情，请核对开售时间。';
   }catch(e){
    selected={...row,at:null};
    note='大麦详情暂时无法核对，已留空开售时间，请手动确认。'
   }finally{
    if(seq===findSeq){
     searching=false;
     if(found)renderResults();
     else{set(button,row.at&&row.at>now()?'设提醒':'手动填写');buttons()}
    }
   }
  }else if(row.source==='calendar'){
   note='时间来自昱见LIVE 预告，链接为大麦搜索页。请核对轮次和时间，可换成对应场次链接。'
  }else note='请在淘票票核对片名和开售时间。';
  if(seq!==findSeq||!local||panel.hidden||form.open||remove.open||saving||!available)return;
  if(selected.at&&selected.at<=now()){
   note='这一轮开售时间已过。若有新一轮，请按新公告填写日期和时间。';
   selected={...selected,at:null}
  }
  showForm({...selected,title:Array.from(selected.title).slice(0,60).join('')},note)
 }
 $('#ticketLookup').onsubmit=async e=>{
  e.preventDefault();
  if(!local||searching)return;
  const seq=++findSeq, q=query.value.trim();
  searching=true;found=[];findNote=q.includes('://')?'正在读取公开详情…':'正在查询公开开票日历…';
  renderResults();
  try{
   const result=await api('tickets/find',{query:q});
   if(seq!==findSeq||!local)return;
   found=result.rows;
   findNote=result.note||(!found.length?(q?'没有匹配的场次。试试艺人名、城市，或粘贴大麦详情链接。':'暂时没有即将开售的场次。'):'')
  }catch(e){
   if(seq!==findSeq)return;
   findNote=e.status?e.message:'查询未完成。请稍后重试，或点「新建提醒」手动填写。'
  }finally{
   if(seq===findSeq){searching=false;renderResults()}
  }
 };
 query.oninput=()=>{
  if(searching||found!==null){findSeq++;searching=false;found=null;findNote='';renderResults()}
  else buttons()
 };
 $('#ticketBack').onclick=()=>{resetLookup();query.focus()};
 $('#ticketFold').onclick=()=>{folded=!results.hidden;renderResults()};
 editor.oninput=()=>{resetError();scheduleNote()};
 editor.onsubmit=e=>{
  e.preventDefault();resetError();
  if(!name.value.trim())return report('请填写演出或电影名称。',name);
  let url;
  try{url=new URL(link.value.trim())}catch{}
  if(!url||url.protocol!=='https:'||url.username||url.password||url.port||!/(^|\.)(damai\.cn|taopiaopiao\.com)$/.test(url.hostname)){
   return report('请粘贴大麦或淘票票的官方 HTTPS 购票链接。',link)
  }
  if(!date.value||!date.validity.valid)return report('请选择今天或之后的开售日期。',date);
  if(!Number.isFinite(valueAt())||valueAt()<=now())return report('请填写晚于当前时间的开售时间。',time);
  write({action:'save',...(editing?{id:editing}:{}),title:name.value.trim(),url:link.value.trim(),at:valueAt(),lead:Number(lead.value)})
 };
 $('#ticketNew').onclick=()=>showForm(null);
 $('#ticketRemove').onclick=()=>write({action:'delete',id:deleting});
 for(const el of all('.ticket-dialog .ticket-cancel,.ticket-close'))el.onclick=()=>el.closest('dialog').close();
 for(const dialog of [form,remove])dialog.oncancel=e=>{if(saving)e.preventDefault()};
 function route(){
  if(local&&!panel.hidden)poll();
  drawClocks()
 }
 function sync(){
  if(local===!!data?.local)return;
  local=!!data?.local;nav.hidden=!local;generation++;
  if(!local){
   form.close();remove.close();editor.reset();available=false;nodes=[];entries=[];lastKey='';list.replaceChildren();
   previewKey='';upcoming=[];resetLookup();
   text('ticketAnnouncement','');set(banner.querySelector('span'),'')
  }
  navigate();
  if(local)poll()
 }
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)route()});
 setInterval(()=>{
  if(!local||document.hidden)return;
  drawClocks();
  if(Date.now()>=nextPoll)poll()
 },250);
 return {route,sync}
})();
window.ticketDesk.sync();
