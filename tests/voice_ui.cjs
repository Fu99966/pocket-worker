// All requests (including new tabs) are intercepted. No device, audio, or network.
const {chromium}=require('playwright');
const assert=require('node:assert/strict'), path=require('node:path');
(async()=>{
 const browser=await chromium.launch({channel:process.env.PW_BROWSER||'chrome',headless:true});
 try{
  const context=await browser.newContext({serviceWorkers:'block',timezoneId:'America/Los_Angeles',
   viewport:{width:1280,height:900}});
  const page=await context.newPage();
  page.setDefaultTimeout(4000);
  const origin='http://127.0.0.1:18096', errors=[], actions=[];
  const at=Date.parse('2026-12-15T14:30:00+08:00')/1000;
  const voice={stage:'ready',issue:'',reply:'',items:[]};
  const state={local:true,connected:true,pending:0,busy:false,ms:120000,live:4,fail:0,page:0,events:[],
   jobs:{github:{},requests:{}},status:'none',release:'v1.0',voice};
  let reject=false;
  page.on('pageerror',e=>errors.push(e.message));
  await context.route('**/*',async route=>{
   const req=route.request(), url=new URL(req.url()), p=url.pathname;
   const unexpected=()=>{errors.push('Unexpected request '+req.method()+' '+p);return route.abort()};
   if(url.origin!==origin)return unexpected();
   if(req.method()==='GET'){
    const now=Date.now()/1000;
    if(p==='/api/state')return route.fulfill({json:{...state,now,lastSeen:now}});
    if(p==='/api/tickets')return route.fulfill({json:{now,items:[]}});
    if(!['/','/app.js','/style.css','/studio.js','/cat.svg','/tickets.css','/tickets.js'].includes(p))return unexpected();
    return route.fulfill({path:path.join(__dirname,'..','web','static',p==='/'?'index.html':p.slice(1))});
   }
   if(!state.local||p!=='/api/voice/cancel'||req.method()!=='POST'||req.headers()['x-pw']!=='1')return unexpected();
   const body=req.postDataJSON();
   actions.push(body);
   if(reject)return route.fulfill({status:400,json:{error:'移除失败'}});
   voice.items=voice.items.filter(r=>r.id!==body.id);
   return route.fulfill({json:{ok:true}});
  });
  const box=page.locator('#voice'), list=page.locator('#voiceReminders'), reply=page.locator('#voiceReply');
  const shot=async name=>{
   if(process.env.SHOTS)await box.screenshot({path:path.join(process.env.SHOTS,name+'.png')});
  };
  async function show(stage,title){
   voice.stage=stage;
   await page.evaluate(()=>refresh());
   await box.getByText(title,{exact:true}).waitFor();
  }
  async function checkWidths(scene){
   for(const width of [320,1280]){
    await page.setViewportSize({width,height:900});
    const overflow=await page.evaluate(()=>[document.documentElement,...document.querySelectorAll('#voice,#voiceReminders,#voice li')]
     .filter(el=>el.scrollWidth>el.clientWidth+1).map(el=>[el.id||el.tagName,el.scrollWidth,el.clientWidth]));
    assert.deepEqual(overflow,[],scene+' at '+width+'px');
    await shot(scene+'-'+width);
   }
  }
  await page.goto(origin+'/');
  await box.waitFor();
  await show('ready','按住蓝色 B1 说话');
  assert.match(await page.innerText('#voiceHint'),/十分钟后提醒我喝水/);
  assert(await list.isHidden()&&await reply.isHidden());
  await checkWidths('ready');
  state.busy=true;
  await show('ready','语音稍后可用');
  state.busy=false;
  voice.reply='好的，明天14点30分提醒你开会。';
  await show('listen','正在听，松开 B1 即可');
  assert(await reply.isHidden());
  assert.match(await page.innerText('#voiceHint'),/10 秒/);
  await shot('listen');
  await show('processing','正在本机处理');
  assert(await reply.isHidden());
  voice.issue='请检查移远黑板连接。';
  await show('error','语音暂不可用');
  assert.equal(await page.innerText('#voiceHint'),voice.issue);
  voice.issue='';
  state.connected=false;
  await show('ready','等待语音连接');
  state.connected=true;
  const id='a'.repeat(24);
  voice.items=[{id,title:'开会',at,state:'pending'},
   {id:'b'.repeat(24),title:'倒计时',at:at-120,state:'sent'},
   {id:'c'.repeat(24),title:'出发',at:at-180,state:'failed'},
   {id:'d'.repeat(24),title:'喝水',at:at-200,state:'missed'}];
  await show('ready','按住蓝色 B1 说话');
  assert.match(await reply.innerText(),/明天14点30分提醒你开会/);
  await list.locator('summary').click();
  const rows=list.locator('li');
  assert.equal(await rows.count(),4);
  assert.match(await rows.first().innerText(),/开会 · 12-15 14:30:00（北京时间） · 待提醒/);
  for(const status of ['已请求通知','通知未确认','已错过'])assert((await list.innerText()).includes(status));
  await checkWidths('items');
  async function attempt(accept){
   let prompt;
   page.once('dialog',async dialog=>{
    prompt=dialog.message();
    await (accept?dialog.accept():dialog.dismiss());
   });
   await list.getByRole('button',{name:'取消提醒「开会」'}).click();
   assert.match(prompt,/开会/);
  }
  await attempt(false);
  assert.deepEqual(actions,[]);
  reject=true;
  await attempt(true);
  await page.getByText('未能移除，请刷新后再试。',{exact:true}).waitFor();
  assert.equal(await rows.count(),4);
  reject=false;
  await attempt(true);
  await list.getByText('语音提醒 · 0 条待办',{exact:true}).waitFor();
  assert.equal(await rows.count(),3);
  assert.deepEqual(actions,[{id},{id}]);
  state.local=false;
  await page.evaluate(()=>refresh());
  await box.waitFor({state:'hidden'});
  delete state.voice;
  await page.reload();
  await page.locator('.wire.online').waitFor();
  assert(await box.isHidden());
  assert.equal(await rows.count(),0);
  assert.equal(await reply.textContent(),'');
  assert.deepEqual(errors,[]);
  console.log('PASS isolated voice UI, status, UTC+8, cancel/decline/failure, LAN isolation, 320/1280px');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
