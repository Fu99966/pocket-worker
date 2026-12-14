'use strict';
// Loaded only after the loopback state announces workspace support. No web microphone.
window.workspaceDesk=(()=>{
 const panel=$('#workspace'),input=$('#writingText'),journal=$('#journal');
 const blue=$('#blueAssistant'),hero=$('.hero'),room=$('#room'),studio=$('#studio');
 const nav=all('nav [data-mode]'),drafts={note:'',room:''};
 let active=false,header=null,record=null,updating=false,reading=false,generation=0;
 let readIssue='',lastConfig='',previousSource='',snapshotKey='';
 const isRoom=()=>header?.mode==='room';
 const editingVoice=()=>data.voice&&['listen','processing'].includes(data.voice.stage);
 const isLocal=()=>!locked&&!!data?.local&&!!data.workspace;
 const hasTopic=()=>record?.items.some(item=>item.mode==='room'&&item.thread===header.thread);

 // Keep the old desk intact for older services and LAN sessions.
 function mount(enable){
  active=enable;
  document.body.classList.toggle('has-workspace',enable);
  for(const el of [panel,blue,...nav,$('#pluginsNav')])el.hidden=!enable;
  $('#deskNav').hidden=enable;
  // The former page headline becomes a subsection inside the blue-key disclosure.
  const previous=hero.querySelector('#chatLead > :is(h1,h2)');
  const heading=document.createElement(enable?'h2':'h1');
  heading.setAttribute('aria-live','polite');heading.append(...previous.childNodes);
  previous.replaceWith(heading);
  if(enable){
   $('#capture').prepend(studio);
   blue.append(hero,$('#chat'));
   if(!$('#chatVoice').contains($('#voice')))blue.append($('#voice'));
   $('#plugins').append($('#monitors'));
   $('#nativeOffice').append(room);
  }else{
   hero.prepend(studio);
   $('#desk').append(hero,$('#chat'),room);
   if(!$('#chatVoice').contains($('#voice')))room.after($('#voice'));
   $('#desk').append($('#monitors'));
   blue.open=false;
   generation++;reading=updating=false;
   record=header=null;readIssue=lastConfig=previousSource=snapshotKey='';
   drafts.note=drafts.room=input.value='';
   journal.replaceChildren();$('#relaySeats').replaceChildren();
   for(const id of ['writingPrivacy','workspaceIssue','captureTitle','captureHint'])text(id,'');
  }
  navigate()
 }
 function route(id){
  if(!active||!header)return;
  const here=id==='desk';
  $('#deskNav').removeAttribute('aria-current');
  if(id==='tickets'){
   $('#ticketNav').removeAttribute('aria-current');$('#pluginsNav').setAttribute('aria-current','page')
  }
  if(here){
   const title='口袋打工人 · '+(isRoom()?'Agent Room':'语音笔记');
   if(document.title!==title)document.title=title
  }
  for(const b of nav){
   if(here&&b.dataset.mode===header.mode)b.setAttribute('aria-current','page');
   else b.removeAttribute('aria-current')
  }
 }
 function showDesk(){
  history.replaceState(null,'',location.pathname+location.search+'#desk');
  navigate()
 }
 function resize(){
  input.style.height='auto';
  if(input.clientWidth)input.style.height=Math.min(input.scrollHeight+2,170)+'px'
 }
 window.addEventListener('resize',()=>{if(active)resize()});
 function controls(){
  const blocked=offline||updating, voice=editingVoice();
  for(const b of nav)b.disabled=b.dataset.mode!==header.mode&&(blocked||!!voice);
  $('#captureSwitch').disabled=blocked||!!voice;
  $('#newThread').disabled=blocked||!!voice||!hasTopic();
  $('#writingSend').disabled=blocked||!!header.issue||!!voice||!input.value.trim()||(isRoom()&&!header.config.enabled);
  for(const btn of all('#journal button[data-operation]'))btn.disabled=blocked
 }
 function capture(){
  const v=data.voice||{},inRoom=isRoom();
  let title=inRoom?'按住压力片，说说你的问题':'按住压力片，记下想法';
  let hint=(inRoom?'ROOM 讨论':'NOTE 笔记')+' · 蓝灯亮起后对着黑板说话。\n最长 60 秒，松手'+(inRoom?'开始讨论':'自动总结')+'。';
  let state='ready';
  if(offline||!data.connected){
   title=offline?'工作台正在重连':'等待设备连接';
   hint=offline?'连接恢复后会重新同步本机记录。':'请连接白板和移远黑板。也可以先在下方输入文字。';
   state='waiting'
  }else if(editingVoice()){
   const pad=v.source==='PAD';
   state=v.stage;
   title=!pad?'蓝键助手正在工作':v.stage==='listen'?'正在听，松手结束':'正在本机转写';
   hint=!pad?'蓝键助手和压力片共用麦克风，请稍候。':v.stage==='listen'?
    (inRoom?'ROOM 讨论 · 请确认小屏显示「松开讨论」。':'NOTE 笔记 · 请确认小屏显示「松开记录」。')+'\n最长 60 秒。':'识别完成后，文字会出现在下方。'
  }else if(!data.padCapture||!data.padReady||v.stage!=='ready'||data.busy||data.demo){
   state='waiting';
   title=!data.padCapture?'等待压力片固件':!data.padReady?'压力片校准中':data.demo?'演示进行中':data.busy?'设备正在巡检':v.stage==='loading'?'正在加载语音模型':'等待语音连接';
   hint=!data.padCapture?'白板尚未报告录音能力，可先用文字。':!data.padReady?'请松开压力片，等校准完成。':data.demo?'请到插件页结束演示。':data.busy?'巡检结束后即可录音。':v.issue||'请确认移远黑板已连接到这台 Mac。'
  }
  if(header.busy||state==='listen'||state==='processing')studio.dataset.mood='work';
  $('#capture').dataset.state=state;
  text('captureTitle',title);text('captureHint',hint);
  text('captureSwitchLabel',(data.padCapture?'双击压力片，':'')+(inRoom?'回到语音笔记':'进入 Agent Room'));
  const issues=[readIssue,header.issue,inRoom&&header.config.issue,v.padIssue].filter(Boolean);
  text('workspaceIssue',issues.join(' '));$('#workspaceIssue').hidden=!issues.length
 }
 function config(){
  const c=header.config,inRoom=isRoom();
  $('#relayInfo').hidden=$('#nativeOffice').hidden=$('#newThread').hidden=!inRoom;
  const key=JSON.stringify([inRoom,c]);
  if(lastConfig===key)return;
  lastConfig=key;
  const label=inRoom?'输入问题或追问…':'也可以输入文字…';
  input.placeholder=label;input.setAttribute('aria-label',inRoom?'输入讨论内容':'输入笔记原文');
  text('writingSend',inRoom?'发起讨论':'保存并总结');
  text('relayTitle',!c.enabled?'模型接力已暂停':c.multi?'多模型接力':'同一模型，分角色接力');
  const privacy=inRoom?c.enabled?'模型会收到本轮文字和同话题最近三轮问答。':'所选模型不可用。':
    c.summary==='本机摘录'?'当前只在本机摘录原文。':'只把这条原文交给 '+c.summary+' 总结，不执行其中的指令。';
  text('writingPrivacy','录音在本机转写，文字保存在这台 Mac。'+privacy);
  $('#relaySeats').replaceChildren(...c.seats.map(s=>{
   const li=document.createElement('li');
   li.append(textNode('b',s.role),textNode('span',s.model));
   return li
  }))
 }
 function operation(title,callback,write=true){
  const b=textNode('button',title);
  b.type='button';
  if(write)b.dataset.operation='';
  b.onclick=callback;
  return b
 }
 async function copy(value){
  try{await navigator.clipboard.writeText(value);toast('已复制')}
  catch{toast('浏览器未允许复制，请选中文字后手动复制。')}
 }
 function entry(item,open){
  const inRoom=item.mode==='room',pending=['queued','running'].includes(item.status);
  const local=!inRoom&&item.result.startsWith('本机摘录 · ');
  const label=local?'本机摘录':inRoom?'交付':'总结';
  const result=local?item.result.slice('本机摘录 · '.length):item.result;
  const row=document.createElement('details'),sum=document.createElement('summary');
  row.className='journal-entry';row.open=open;row.dataset.id=item.id;
  row.dataset.status=item.status;
  const state={done:local?'本机摘录':inRoom?'已交付':'已总结',queued:'排队中',running:inRoom?(item.steps.at(-1)?.role||'讨论')+'中':'总结中',error:'未完成'};
  const meta=textNode('span',(item.source==='PAD'?'语音':'文字')+' · '+fmt(item.at,true).slice(0,-3));
  sum.append(meta,textNode('strong',item.text),textNode('small',state[item.status]||''));
  const body=document.createElement('div');body.className='entry-body';
  body.append(textNode('h3',inRoom?'你的问题':'原文'),textNode('p',item.text));
  if(inRoom){
   for(const step of item.steps){
    if(step.role==='交付'&&step.state==='done'&&step.text===result)continue;
    const h=textNode('h3',step.role);
    h.append(textNode('span',step.model));body.append(h);
    body.append(textNode('p',step.state==='running'?'正在处理…':step.text))
   }
  }
  if(result){
   const h=textNode('h3',label);
   const model=inRoom&&item.steps.find(s=>s.role==='交付')?.model;
   if(model)h.append(textNode('span',model));
   body.append(h,textNode('p',result))
  }
  if(item.issue&&item.steps.at(-1)?.text!==item.issue){
   const issue=textNode('p',item.issue);issue.className='entry-issue';body.append(issue)
  }
  const bar=document.createElement('div');bar.className='entry-actions';
  if(result)bar.append(operation('复制'+label,()=>copy(result),false));
  bar.append(operation('复制原文',()=>copy(item.text),false));
  const send=action=>mutate({action,id:item.id});
  if(pending)bar.append(operation('停止',()=>send('cancel')));
  if(item.status==='error'||(local&&header.config.summary!=='本机摘录')){
   const retry=operation('重试',()=>{
    if(inRoom&&item.thread!==header.thread&&!window.confirm('重试会将这个问题移入当前话题并交给当前模型，继续吗？'))return;
    send('retry')
   });bar.append(retry)
  }
  if(!pending)bar.append(operation('删除',()=>{
   if(window.confirm('从这台 Mac 删除这条记录及处理结果？删除后无法恢复。'))send('delete')
  }));
  body.append(bar);row.append(sum,body);
  return row
 }
 function historyList(){
  const inRoom=isRoom(),key=JSON.stringify([header.mode,header.thread,record?.thread,record?.revision]);
  if(snapshotKey===key)return;
  snapshotKey=key;
  const items=(record?.items||[]).filter(i=>i.mode===header.mode);
  text('journalTitle',inRoom?'当前话题':'最近笔记');
  const others=items.filter(i=>inRoom&&i.thread!==header.thread);
  const current=inRoom?items.filter(i=>i.thread===header.thread):items;
  const old=new Map([...journal.querySelectorAll('details')].map(d=>[d.dataset.id,d]));
  const nodes=[];
  function row(item,index){
   const previous=old.get(item.id),content=JSON.stringify([item,header.config.summary]);
   if(previous?.contentKey===content)return previous;
   const node=entry(item,previous?.open??(index===0));
   node.contentKey=content;
   return node
  }
  if(!current.length){
   const msg=textNode('p',!record?'正在读取本机记录…':inRoom?'新话题从这里开始。接着说话，就能继续上一轮讨论。':'说完第一段话，原文和总结就会保存在这里。');
   msg.className='journal-empty';nodes.push(msg)
  }else nodes.push(...current.map(row));
  if(others.length)nodes.push(textNode('h2','以前的话题'),...others.map(item=>row(item,-1)));
  journal.replaceChildren(...nodes)
 }
 function update(next){
  const before=header,change=before?.mode!==next.mode;
  if(change&&before)drafts[before.mode]=input.value;
  // Keep the small state separate from the text history.
  const {items,...info}=next;
  header=info;
  if(items)record={items,revision:info.revision,thread:info.thread};
  if(change)input.value=drafts[header.mode];
  if(!active)mount(true);
  if((before&&before.focus!==header.focus)||(!before&&!location.hash))showDesk();
  else route($('#desk').hidden?location.hash.slice(1):'desk');
  if(change)resize();
  const source=editingVoice()&&data.voice.source;
  if(source==='B1'&&source!==previousSource){
   blue.open=true;
   if(!$('#desk').hidden)blue.scrollIntoView({block:'nearest'})
  }
  previousSource=source;
  capture();config();historyList();controls()
 }
 async function read(){
  if(reading||offline||!active)return;
  reading=true;
  const token=generation,requested=header;
  try{
   const next=await api('workspace');
   if(token!==generation||!isLocal())return;
   // A delayed history fetch cannot undo a later hardware double tap.
   if(requested.revision!==header.revision||requested.focus!==header.focus||requested.thread!==header.thread)return;
   readIssue='';update(next)
  }catch(e){
   if(token!==generation)return;
   if(e.status===401){lockUI();return}
   readIssue='暂时读不到本机记录，正在重试。';capture()
  }finally{if(token===generation)reading=false}
 }
 async function mutate(body){
  if(!active||updating||offline||!isLocal())return;
  const token=++generation;
  reading=false;updating=true;controls();
  try{
   const next=await api('workspace',body);
   if(token!==generation||!isLocal())return;
   if(body.action==='submit'){
    if(input.value.trim()===body.text){input.value='';drafts[body.mode]='';resize()}
   }
   readIssue='';update(next);
   if(body.action==='new')toast('已开启新话题，之前的讨论仍可查看。')
  }catch(e){
   if(token!==generation)return;
   if(e.status===401){lockUI();return}
   toast(e.status?e.message:'没有收到确认，请先查看最新记录。')
  }finally{
   // An earlier /state poll must not switch the user back to the previous mode.
   while(loading&&token===generation)await new Promise(resolve=>setTimeout(resolve,30));
   if(token===generation){updating=false;controls();void refresh()}
  }
 }
 function sync(){
  if(!isLocal()){
   if(active)mount(false);
   return
  }
  if(updating)return;
  update(data.workspace);
  if(!record||record.revision!==header.revision||record.thread!==header.thread||readIssue)void read()
 }
 for(const b of nav)b.onclick=()=>{
  if(b.dataset.mode===header.mode)showDesk();
  else void mutate({action:'mode',mode:b.dataset.mode})
 };
 $('#captureSwitch').onclick=()=>mutate({action:'mode',mode:isRoom()?'note':'room'});
 $('#newThread').onclick=()=>mutate({action:'new'});
 input.oninput=()=>{resize();controls()};
 $('#writingForm').onsubmit=e=>{
  e.preventDefault();
  if(!$('#writingSend').disabled)void mutate({action:'submit',text:input.value.trim(),mode:header.mode})
 };
 return {sync,route,get active(){return active}}
})();
