// Isolated browser only. No loopback service, hardware, cloud models or real data.
const {chromium}=require('playwright'), assert=require('node:assert/strict'),path=require('node:path');
(async()=>{
 const browser=await chromium.launch({channel:process.env.PW_BROWSER||'chrome',headless:true});
 try{
  const origin='http://127.0.0.1:18141', errors=[],posts=[];
  const ctx=await browser.newContext({serviceWorkers:'block',timezoneId:'Asia/Shanghai',reducedMotion:'reduce'});
  const page=await ctx.newPage();
  page.on('pageerror',e=>errors.push(e.message));
  page.setDefaultTimeout(4000);
  const items=[], seats=['提案','评审','交付'].map((role,i)=>({role,model:i===1?'Qwen 3':'Codex',provider:i===1?'ollama':'codex',inherited:i!==1}));
  const config={seats,multi:true,enabled:true,issue:'',summary:'Codex'};
  const workspace={mode:'note',revision:1,focus:0,thread:'initial',busy:false,issue:'',config};
  const room={connected:true,name:'演示',online:0,total:2,mode:'observe',hardware:true,members:[],tasks:[],todo:0,doing:0,review:0,blocked:0,done:0};
  const voice={stage:'ready',source:'',items:[],reply:'',issue:''};
  const chat={provider:'codex',name:'Codex',ready:true,stage:'idle',turns:[],revision:0};
  const state={local:true,connected:true,busy:false,pending:0,ms:120000,live:1,fail:0,page:0,events:[],jobs:{github:{},requests:{}},
   status:'none',release:'v1.0',voice,room,chat,workspace,padReady:true,padCapture:true};
  let reject=false,reads=0,down=false;
  const item=(text,mode='note',source='PAD')=>({id:String(items.length+1).padStart(24,'0'),mode,source,
   at:1797148800,thread:workspace.thread,status:'queued',text,result:'',steps:[],issue:''});
  await ctx.route('**/*',async route=>{
   const req=route.request(),url=new URL(req.url()),p=url.pathname;
   const unexpected=()=>{errors.push('Unexpected '+req.method()+' '+p);return route.abort()};
   if(url.origin!==origin)return unexpected();
   if(p==='/api/state'){
    const now=Date.now()/1000;
    return down?route.abort():route.fulfill({json:{...state,now,lastSeen:now}})
   }
   if(p==='/api/tickets'&&req.method()==='GET')return route.fulfill({json:{now:Date.now()/1000,items:[]}});
   if(p==='/api/workspace'){
    if(!state.local)return unexpected();
    if(req.method()==='POST'){
     if(req.headers()['x-pw']!=='1')return unexpected();
     const b=req.postDataJSON(),r=items.find(i=>i.id===b.id);
     posts.push(b);
     if(reject)return route.fulfill({status:409,json:{error:'模式已切换，请确认后再发送。'}});
     workspace.revision++;
     if(b.action==='mode'){workspace.mode=b.mode;workspace.focus++}
     else if(b.action==='submit'){items.unshift(item(b.text,b.mode,'text'));workspace.focus++}
     else if(b.action==='cancel')Object.assign(r,{status:'error',issue:'已停止，原文已保留。'});
     else if(b.action==='new')workspace.thread='next';
     else if(b.action==='retry')Object.assign(r,{status:'queued',issue:'',thread:workspace.thread});
     else if(b.action==='delete')items.splice(items.indexOf(r),1);
     else return unexpected()
    }else reads++;
    return route.fulfill({json:{...workspace,items}})
   }
   if(!['/','/app.js','/studio.js','/style.css','/cat.svg','/workspace.js','/workspace.css','/tickets.js','/tickets.css'].includes(p))return unexpected();
   return route.fulfill({path:path.join(__dirname,'..','web','static',p==='/'?'index.html':p.slice(1))})
  });
  const draw=async()=>page.evaluate(async()=>{while(loading)await new Promise(r=>setTimeout(r,20));await refresh()});
  const wait=async(s,value)=>page.waitForFunction(([s,v])=>document.querySelector(s)?.innerText?.includes(v),[s,value]);
  const click=s=>page.locator(s).click();
  async function view(scene){
   if(process.env.SHOTS)await page.locator('#toast').waitFor({state:'hidden'});
   for(const width of [320,390,721,768,841,991,1024,1280]){
    await page.setViewportSize({width,height:width>720?960:844});
    const overflow=await page.evaluate(()=>[document.documentElement,...document.querySelectorAll('#workspace,#writing,#relaySeats,#journal,.entry-body,nav,.top')].filter(e=>e.clientWidth&&e.scrollWidth>e.clientWidth+1).map(e=>e.id||e.tagName));
    assert.deepEqual(overflow,[],scene+' '+width);
    if(process.env.SHOTS&&[390,768,1280].includes(width)){
     await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))));
     await page.screenshot({path:path.join(process.env.SHOTS,scene+'-'+width+'.png'),fullPage:await page.evaluate(()=>document.documentElement.scrollHeight>innerHeight)})
    }
   }
  }
  await page.goto(origin+'/');
  await wait('#journal','原文和总结');
  await page.waitForFunction(()=>document.querySelector('#studio').getContext('2d').getImageData(120,60,1,1).data[3]>0);
  assert.equal(await page.title(),'口袋打工人 · 语音笔记');
  assert(await page.locator('#ticketNav').isHidden());
  assert(await page.locator('#chatLead').isHidden());
  assert.match(await page.innerText('#captureHint'),/NOTE 笔记.*蓝灯.*60 秒/s);
  const first=reads;await draw();assert.equal(first,reads);
  await view('empty');
  await click('#pluginsNav');
  await click('#ticketPlugin');
  await page.locator('#ticketHeading').waitFor();
  await draw();assert(await page.locator('#tickets').isVisible());
  voice.source='PAD';voice.stage='listen';workspace.focus++;await draw();
  await wait('#captureTitle','正在听');assert(await page.locator('#agentNav').isDisabled());
  assert.match(await page.innerText('#captureHint'),/^NOTE .*松开记录/);
  voice.stage='processing';await draw();assert(await page.locator('#captureSwitch').isDisabled());
  voice.stage='ready';
  voice.padIssue='没有听清，请重新说一次。';await draw();await wait('#workspaceIssue','没有听清');
  voice.padIssue='';
  const note=item('周五下午去社区中心，带上两块开发板和压力片。先做一个按住说话的演示，记得提前找小梁借个音箱。');
  items.push(note);workspace.revision++;await draw();
  await wait('#journal','排队中');
  Object.assign(note,{status:'done',result:'周五下午到社区中心演示按压录音。带两块开发板和压力片，提前向小梁借音箱。'});
  workspace.revision++;await draw();await wait('#journal','提前向小梁');
  await view('notes');
  await page.fill('#writingText','保留笔记草稿');
  await click('#agentNav');await wait('#journalTitle','当前话题');
  assert.deepEqual(posts[0],{action:'mode',mode:'room'});
  assert.match(await page.innerText('#captureHint'),/^ROOM 讨论/);
  voice.source='PAD';voice.stage='listen';await draw();
  assert.match(await page.innerText('#captureHint'),/^ROOM .*松开讨论/);
  voice.stage='ready';await draw();
  assert.equal(await page.inputValue('#writingText'),'');
  assert(await page.locator('#nativeOffice #room').isVisible());
  assert.doesNotMatch(await page.innerText('#roomHint'),/压力片/);
  assert(!((await page.textContent('#workspace')).includes(note.text)));
  await page.fill('#writingText','把社区演示写成一句能让小朋友听懂的开场白。');
  reject=true;await click('#writingSend');await wait('#toast','模式已切换');
  assert(await page.inputValue('#writingText'));
  reject=false;await click('#writingSend');await wait('#journal','排队中');
  assert.equal(posts.at(-1).mode,'room');
  await click('button:text-is("停止")');await wait('#journal','已停止');
  await click('button:text-is("重试")');await wait('#journal','排队中');
  const topic=items[0];
  topic.status='running';
  topic.steps=[{...seats[0],state:'done',text:'拿压力片当作小猫的耳朵，让孩子说出今天最开心的事。'},{...seats[1],state:'running',text:''}];
  workspace.revision++;await draw();await wait('#journal','评审中');
  await view('discussing');
  topic.steps[1].state='done';topic.steps[1].text='先说清楚要按住，等蓝灯亮再开口。';
  topic.status='done';topic.result='轻轻按住小猫的耳朵，等蓝灯亮了，告诉它今天哪件事让你笑得最开心？';
  topic.steps.push({...seats[2],state:'done',text:topic.result});
  workspace.revision++;await draw();await wait('#journal',topic.result);
  assert.equal(await page.getByText(topic.result,{exact:true}).count(),1);
  await view('room');
  await click('#newThread');await wait('#journal','以前的话题');
  assert.equal(posts.at(-1).action,'new');
  await page.fill('#writingText','讨论草稿');
  await click('#pluginsNav');workspace.mode='note';workspace.revision++;workspace.focus++;await draw();
  await wait('#journalTitle','最近笔记');
  assert.equal(await page.inputValue('#writingText'),'保留笔记草稿');
  assert(await page.locator('#nativeOffice').isHidden());
  const raw='<img src="/leak">'+'W'.repeat(330);
  note.text=raw;note.result='本机摘录 · '+raw;workspace.revision++;await draw();
  await wait('#journal','本机摘录');assert.equal(await page.locator('#journal img').count(),0);
  await view('long');
  page.once('dialog',d=>d.accept());await click('button:text-is("删除")');await wait('#journal','原文和总结');
  assert.equal(posts.at(-1).action,'delete');
  voice.source='B1';voice.stage='listen';await draw();
  await page.locator('#chatLead').waitFor();assert.match(await page.innerText('#chatLead'),/B1/);
  voice.stage='ready';state.padCapture=false;await draw();await wait('#captureTitle','等待压力片固件');
  down=true;await draw();await wait('#captureTitle','重连');assert(await page.locator('#writingSend').isDisabled());
  down=false;await draw();await click('#agentNav');await wait('#journal','以前的话题');
  assert.equal(await page.inputValue('#writingText'),'讨论草稿');
  state.local=false;delete state.workspace;delete state.chat;delete state.room;delete state.voice;
  await draw();
  assert(await page.locator('#workspace').isHidden()&&await page.locator('#pluginsNav').isHidden());
  assert.equal(await page.inputValue('#writingText'),'');
  assert.equal(await page.textContent('#journal'),'');
  assert(await page.locator('#desk .hero #studio').isVisible());
  assert.deepEqual(errors,[]);
  console.log('PASS isolated workspace UI, physical focus, notes, relay, drafts, actions, legacy tools, LAN privacy and 320-1280px')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
