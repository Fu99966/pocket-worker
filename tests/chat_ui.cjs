// No microphone, network, or model access. All state and action requests are mocked.
const {chromium}=require('playwright');
const assert=require('node:assert/strict'), path=require('node:path');
(async()=>{
 const browser=await chromium.launch({channel:process.env.PW_BROWSER||'chrome',headless:true});
 try{
  const context=await browser.newContext({serviceWorkers:'block',timezoneId:'Asia/Shanghai',
   viewport:{width:1280,height:900}});
  const page=await context.newPage();
  page.setDefaultTimeout(4000);
  const origin='http://127.0.0.1:18103', errors=[], actions=[];
  const defaults=()=>({provider:'codex',name:'Codex',ready:true,issue:'',stage:'idle',turns:[],pending:'',revision:0});
  const room={connected:true,name:'1',issue:'',online:0,total:2,doing:0,todo:0,review:0,blocked:0,done:6,
   members:[],mode:'observe',hardware:true,worker:false,updated:1797148800,tasks:[]};
  const voice={stage:'ready',issue:'',reply:'',items:[]};
  const state={local:true,connected:true,pending:0,busy:false,ms:120000,live:4,fail:0,page:0,events:[],
   jobs:{github:{},requests:{}},status:'none',release:'v1.0',voice,room,padReady:true,chat:defaults()};
  let reject=false,offline=false,holdPoll=null;
  page.on('pageerror',e=>errors.push(e.message));
  await context.route('**/*',async route=>{
   const req=route.request(), url=new URL(req.url()), p=url.pathname;
   const unexpected=()=>{errors.push('Unexpected request '+req.method()+' '+p);return route.abort()};
   if(url.origin!==origin)return unexpected();
   if(req.method()==='POST'){
    if(!state.local||p!=='/api/chat/reset'||req.headers()['x-pw']!=='1')return unexpected();
    const body=req.postDataJSON();
    actions.push(body);
    if(reject){
     state.chat.revision++;
     return route.fulfill({status:409,json:{error:'已更新'}})
    }
    if(body.revision!==state.chat.revision)return unexpected();
    state.chat={...defaults(),revision:state.chat.revision+1};
    return route.fulfill({json:{ok:true}})
   }
   if(req.method()!=='GET')return unexpected();
   const now=Date.now()/1000;
   if(p==='/api/state'){
    if(offline)return route.abort();
    const snap=structuredClone({...state,now,lastSeen:now});
    if(holdPoll)await new Promise(resolve=>{holdPoll.release=resolve});
    return route.fulfill({json:snap})
   }
   if(p==='/api/tickets')return route.fulfill({json:{now,items:[]}});
   if(!['/','/app.js','/style.css','/studio.js','/cat.svg','/tickets.css','/tickets.js'].includes(p))return unexpected();
   return route.fulfill({path:path.join(__dirname,'..','web','static',p==='/'?'index.html':p.slice(1))});
  });
  const box=page.locator('#chat'), latest=page.locator('#chatLatest'), reset=page.locator('#chatReset');
  const draw=()=>page.evaluate(async()=>{
   while(loading)await new Promise(r=>setTimeout(r,10));
   await refresh();
  });
  async function check(scene){
   for(const width of [320,390,720,721,940,1280]){
    await page.setViewportSize({width,height:900});
    const overflow=await page.evaluate(()=>[document.documentElement,...document.querySelectorAll('#chat, #chat *, #chatLead, #statsDock')]
     .filter(el=>el.clientWidth>0&&el.scrollWidth>el.clientWidth+1).map(el=>[el.id||el.tagName,el.scrollWidth,el.clientWidth]));
    assert.deepEqual(overflow,[],scene+' at '+width+'px');
    assert.equal(await page.locator('h1:visible').count(),1);
    if(process.env.SHOTS&&[320,390,721,1280].includes(width)){
     await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))));
     await page.screenshot({path:path.join(process.env.SHOTS,scene+'-'+width+'.png')});
    }
   }
  }
  await page.goto(origin+'/');
  await box.waitFor();
  await page.waitForFunction(()=>document.querySelector('#studio').getContext('2d').getImageData(120,60,1,1).data[3]>0);
  assert.equal(await page.title(),'口袋打工人 · 值班台');
  assert.equal(await page.innerText('#chatModel'),'Codex');
  assert.match(await page.innerText('h1:visible'),/按住蓝色 B1 说话/);
  assert(await reset.isDisabled()&&await page.locator('#chatExamples').isVisible());
  assert(await page.locator('#statsDock #uptime').isVisible()&&await page.locator('#room').isVisible());
  await check('ready');
  voice.stage='listen';await draw();
  assert.match(await page.innerText('h1:visible'),/我在听/);
  voice.stage='processing';await draw();
  assert.match(await page.innerText('h1:visible'),/识别/);
  voice.stage='ready';voice.reply='已交给 Codex。';
  const first={question:'想个用压力传感器玩的小游戏。',answer:'试试「猫爪轻功」。把压力片放在桌上，谁能用最轻的力气唤醒小猫，谁就赢了。'};
  const second={question:'怎么玩才能让全家人都参加？',answer:'玩一轮接力吧。第一位按一下，下一位尽量复现上个人的力度。小猫每次都能猜中，就算全家一起通关。'};
  Object.assign(state.chat,{stage:'thinking',pending:first.question,revision:1});
  await draw();
  assert.match(await page.innerText('h1:visible'),/正在思考/);
  assert.match(await latest.innerText(),/小游戏/);
  assert(await page.locator('#voiceReply').isHidden());
  assert(await reset.isEnabled());
  await check('thinking');
  Object.assign(state.chat,{stage:'answered',pending:'',revision:2,turns:[first,second]});
  await draw();
  assert.match(await latest.innerText(),/接力/);
  assert.match(await page.innerText('#chatHint'),/再说一遍/);
  await check('answered');
  await page.locator('#chatHistory summary').click();
  assert.match(await page.innerText('#chatHistory'),/猫爪/);
  await page.locator('#chatModels summary').click();
  for(const cmd of ['./model codex','./model ollama qwen3:4b','./model command 名称 /绝对路径/可执行文件','./model off']){
   assert((await page.innerText('#chatModels')).includes(cmd))
  }
  const raw='<img src="/leak">',long='Z'.repeat(240);
  state.chat.name=raw+long;state.chat.turns[1]={question:raw+long,answer:raw+'\n'+long};
  state.chat.provider='command';voice.reply='提醒已保存';
  voice.items=[{id:'a'.repeat(24),title:'喝水',at:1797148800,state:'pending'}];
  await draw();
  assert.equal(await latest.locator('img').count(),0);
  assert((await latest.textContent()).includes(raw));
  assert(await page.locator('#voiceReply').isVisible()&&await page.locator('#voiceReminders').isVisible());
  await check('long');
  state.local=false;
  await draw();
  assert(await box.isHidden()&&await reset.isHidden()&&await page.locator('#chatLead').isHidden());
  assert(!(await page.locator('body').textContent()).includes(raw));
  state.local=true;state.chat=undefined;voice.items=[];voice.reply='';
  await draw();
  assert(await box.isHidden()&&await page.locator('#voiceStatus').isVisible());
  state.chat={...defaults(),ready:false,issue:'正在检查本机模型。'};
  await draw();
  assert.match(await page.innerText('#chatConnection'),/检查中/);
  state.chat={...defaults(),ready:false,issue:'Codex 未登录，请先完成登录。'};
  await draw();
  assert.match(await page.innerText('#chatConnection'),/未登录/);
  assert.match(await page.innerText('#chatIssue'),/未登录/);
  assert(await page.locator('#chatWave').isHidden());
  await check('signed-out');
  state.chat={...defaults(),provider:'off',ready:false,name:'已关闭'};
  await draw();
  assert.match(await page.innerText('h1:visible'),/已关闭/);
  state.chat={...defaults(),name:'qwen3:4b',provider:'ollama',stage:'error',issue:'本地模型暂不可用',turns:[first],revision:5};
  await draw();
  assert.match(await page.innerText('#chatIssue'),/本地模型/);
  reject=true;
  await reset.click();
  await page.getByText('对话已更新，请查看后再试。',{exact:true}).waitFor();
  await page.waitForFunction(()=>!document.querySelector('#chatReset').disabled);
  assert.deepEqual(actions,[{revision:5}]);
  assert.match(await latest.innerText(),/猫爪/);
  reject=false;
  Object.assign(state.chat,{stage:'thinking',pending:second.question,issue:''});
  await draw();
  holdPoll={};
  const stale=draw();
  for(let i=0;!holdPoll.release&&i<250;i++)await new Promise(r=>setTimeout(r,10));
  assert(holdPoll.release,'mock poll did not arrive');
  await reset.click();
  await page.getByText('已开始新对话',{exact:true}).waitFor();
  assert(await reset.isDisabled());
  holdPoll.release();holdPoll=null;
  await stale;
  await page.locator('#chatExamples').waitFor();
  assert.deepEqual(actions,[{revision:5},{revision:6}]);
  assert.equal(await latest.textContent(),'');
  offline=true;
  await draw();
  assert(await reset.isDisabled());
  assert.match(await page.innerText('h1:visible'),/重新连接/);
  offline=false;
  await draw();
  assert(await page.locator('#chatReady').isVisible());
  assert.deepEqual(errors,[]);
  console.log('chat UI OK (mock local service, hardware voice states, privacy, narrow screens, reset conflict and stale poll)');
 }finally{await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1});
