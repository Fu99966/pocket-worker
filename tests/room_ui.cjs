// Local fixtures only. Every browser request is intercepted, even for images.
const {chromium}=require('playwright');
const assert=require('node:assert/strict'), path=require('node:path');
(async()=>{
 const browser=await chromium.launch({channel:process.env.PW_BROWSER||'chrome',headless:true});
 try{
  const context=await browser.newContext({serviceWorkers:'block',timezoneId:'Asia/Shanghai',
   viewport:{width:1280,height:900}});
  const page=await context.newPage();
  page.setDefaultTimeout(4000);
  const origin='http://127.0.0.1:18102', errors=[];
  const members=[{name:'栗子',role:'supervisor',online:false},{name:'芋圆',role:'employee',online:false}];
  const room={connected:true,name:'1',issue:'',online:0,total:2,doing:0,todo:0,review:0,blocked:0,done:6,
   members,mode:'observe',hardware:true,worker:false,updated:1797148800,
   tasks:Array.from({length:6},(_,i)=>({title:'整理第 '+(i+1)+' 期素材',status:'approved',progress:100,assignee:'芋圆'}))};
  const voice={stage:'ready',issue:'',reply:'',items:[]};
  const state={local:true,connected:true,padReady:true,pending:0,busy:false,ms:120000,live:4,fail:0,page:0,events:[],
   jobs:{github:{},requests:{}},status:'none',release:'v1.0',voice,room};
  let offline=false;
  page.on('pageerror',e=>errors.push(e.message));
  await context.route('**/*',async route=>{
   const req=route.request(), url=new URL(req.url()), p=url.pathname;
   const unexpected=()=>{errors.push('Unexpected request '+req.method()+' '+p);return route.abort()};
   if(url.origin!==origin||req.method()!=='GET')return unexpected();
   const now=Date.now()/1000;
   if(p==='/api/state')return offline?route.abort():route.fulfill({json:{...state,now,lastSeen:now}});
   if(p==='/api/tickets')return route.fulfill({json:{now,items:[]}});
   if(!['/','/app.js','/style.css','/studio.js','/cat.svg','/tickets.css','/tickets.js'].includes(p))return unexpected();
   return route.fulfill({path:path.join(__dirname,'..','web','static',p==='/'?'index.html':p.slice(1))});
  });
  const box=page.locator('#room'), button=page.locator('#roomToggle'), detail=page.locator('#roomDetail');
  const draw=()=>page.evaluate(async()=>{
   while(loading)await new Promise(r=>setTimeout(r,10));
   await refresh();
  });
  const checkWidths=async scene=>{
   for(const width of [1280,940,751,390,320]){
    await page.setViewportSize({width,height:900});
    const overflow=await page.evaluate(()=>[document.documentElement,...document.querySelectorAll('#room, #room *')]
     .filter(el=>el.scrollWidth>el.clientWidth+1).map(el=>[el.id||el.tagName,el.scrollWidth,el.clientWidth]));
    assert.deepEqual(overflow,[],scene+' at '+width+'px');
    if(process.env.SHOTS&&[320,390,1280].includes(width)){
     await page.screenshot({path:path.join(process.env.SHOTS,scene+'-'+width+'.png')});
    }
   }
  };
  await page.goto(origin+'/');
  await box.waitFor();
  await page.waitForFunction(()=>document.querySelector('#studio').getContext('2d').getImageData(120,60,1,1).data[3]>0);
  assert.equal(await page.title(),'口袋打工人 · 值班台');
  assert(await page.locator('#voice').isVisible()&&await detail.isHidden());
  assert.equal(await page.innerText('#roomDone'),'6');
  assert.equal(await box.getAttribute('data-mood'),'rest');
  assert.equal(await page.innerText('#roomPresence'),'0 / 2 在线');
  assert.match(await page.innerText('#roomHint'),/按住 B1.*汇报进度.*压力片/);
  assert.doesNotMatch(await box.textContent(),/派任务|栗子|整理第/);
  await checkWidths('rest');
  state.padReady=false;
  await draw();
  assert.doesNotMatch(await page.innerText('#roomHint'),/压力片/);
  state.padReady=true;
  room.mode='dispatch';
  await draw();
  assert.doesNotMatch(await box.innerText(),/派任务/);
  const raw='<img src="/leak">',long='W'.repeat(90);
  Object.assign(room,{online:1,doing:1,blocked:2,review:1,todo:1,worker:true});
  members[1].online=true;
  room.tasks.unshift({title:'剪辑办公室花絮',status:'doing',progress:37,assignee:'芋圆'},
   {title:'挑选明天的拍摄选题',status:'submitted',progress:100,assignee:'栗子'},
   {title:'修订脚本',status:'rejected',progress:100,assignee:'芋圆'},
   {title:'补录开场镜头',status:'blocked',progress:0,assignee:'栗子'},
   {title:'收集拍摄参考',status:'todo',progress:0,assignee:''});
  await draw();
  assert.match(await page.innerText('#roomHint'),/派任务/);
  assert.equal(await box.getAttribute('data-mood'),'work');
  await button.focus();
  await page.keyboard.press('Enter');
  assert(await detail.isVisible());
  assert.match(await detail.innerText(),/主管 · 离线/);
  assert.match(await detail.innerText(),/员工 · 在线/);
  assert.match(await detail.innerText(),/37%/);
  assert.equal(await page.innerText('#roomBlocked'),'2');
  assert.equal(await page.innerText('#roomReview'),'1');
  assert.equal(await page.locator('#roomTasks strong').getByText('已验收',{exact:true}).count(),6);
  assert.equal(await page.locator('#roomTasks strong').getByText('已退回',{exact:true}).count(),1);
  await checkWidths('tasks');
  room.tasks[0]={status:'submitted',title:raw+long,assignee:raw+long,result:raw+long};
  room.name=raw+long;
  members[0].name=raw+long;
  voice.stage='error';
  await draw();
  assert.doesNotMatch(await page.innerText('#roomHint'),/派任务|按住 B1/);
  assert.equal(await detail.locator('img').count(),0);
  assert.equal(await detail.locator('#roomTasks p').textContent(),raw+long);
  assert.equal(await button.getAttribute('aria-expanded'),'true');
  await checkWidths('long');
  await button.click();
  assert.equal(await button.getAttribute('aria-expanded'),'false');
  assert(!(await box.textContent()).includes(raw));
  await button.click();
  state.local=false;
  await draw();
  assert(await box.isHidden()&&!(await box.textContent()).includes(raw));
  state.local=true;
  state.room=undefined;
  await draw();
  assert(await box.isHidden());
  state.room={connected:false,issue:'请检查房间数据'};
  await draw();
  assert(await box.isVisible()&&await button.isHidden()&&await detail.isHidden());
  assert.match(await box.innerText(),/请检查房间数据/);
  state.room={connected:true,online:0,total:0,tasks:[],members:[],name:'新房间',done:0,todo:0,review:0,blocked:0,doing:0};
  await draw();
  await button.click();
  assert.match(await detail.innerText(),/还没有任务/);
  await page.emulateMedia({reducedMotion:'reduce'});
  assert.equal(await box.locator('.room-head').evaluate(el=>getComputedStyle(el).animationName),'none');
  offline=true;
  await draw();
  assert(await detail.isHidden()&&await button.isHidden());
  assert.match(await box.innerText(),/等待网页服务/);
  offline=false;
  await draw();
  assert(await detail.isHidden()&&await button.isVisible());
  assert.deepEqual(errors,[]);
  console.log('room UI OK (mock server, local-only, read-only, narrow screens, reconnect)');
 }finally{await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1});
