// Local files and synthetic responses only. Intercept the whole browser context,
// including popups, so an accidental auto-open fails without contacting a seller.
const {chromium}=require('playwright');
const assert=require('node:assert/strict'), path=require('node:path');

(async()=>{
 const browser=await chromium.launch({channel:process.env.PW_BROWSER||'chrome',headless:true});
 try{
  const origin='http://127.0.0.1:18096';
  const context=await browser.newContext({serviceWorkers:'block',timezoneId:'America/Los_Angeles',
   viewport:{width:1280,height:900}});
  const page=await context.newPage(), errors=[], actions=[];
  page.setDefaultTimeout(5000);
  page.on('pageerror',err=>errors.push(err.message));
  const state={connected:true,local:true,pending:0,busy:false,ms:6000,live:2,fail:0,
   events:[],jobs:{github:{},requests:{}},status:'none',release:'v1.0',
   wechat:{state:'on',result:'accepted',code:200}};
  let items=[], offset=0, seq=0;
  const now=()=>Date.now()/1000+offset;
  const sample={title:'【上海】测试<em>音乐会</em>',source:'damai',
   url:'https://detail.damai.cn/item.htm?id=123456',checked:Math.floor(now()),
   at:Math.floor(now()/60)*60+86400,show:'2098.01.01 19:30',venue:'大剧场',price:'¥188'};
  let upcoming=[],lookups=[],mode='';
  await context.route('**/*',async route=>{
   const req=route.request(), url=new URL(req.url());
   if(url.origin!==origin){errors.push('Unexpected external navigation');return route.abort()}
   if(url.pathname==='/api/state'&&req.method()==='GET'){
    return route.fulfill({json:{...state,now:now(),lastSeen:now()}});
   }
   if(url.pathname==='/api/tickets/find'){
    assert(state.local);
    assert.equal(req.method(),'POST');
    assert.equal(req.headers()['x-pw'],'1');
    const {query}=req.postDataJSON();
    lookups.push(query);
    if(mode==='error')return route.fulfill({status:400,json:{error:'未能读取大麦公开详情'}});
    let rows=[sample];
    if(mode==='changed')rows=[{...sample,at:sample.at+3600}];
    if(mode==='none')rows=[];
    if(mode==='pending')rows=[{...sample,at:null}];
    if(mode==='past')rows=[{...sample,at:sample.at-86400*2,source:'calendar'}];
    return route.fulfill({json:{rows,note:''}});
   }
   if(url.pathname==='/api/tickets'){
    assert(state.local,'LAN clients must not fetch ticket data');
    if(req.method()==='POST'){
     assert.equal(req.headers()['x-pw'],'1');
     const body=req.postDataJSON(),{action,id}=body;
     actions.push(body);
     if(action==='save'){
      const {title,url,at,lead}=body;
      assert.equal(Boolean(id),items.length!==0);
      if(id)assert.equal(id,items[0].id);
      const platform=url.includes('taopiaopiao.com')?'淘票票':'大麦';
      items=[{id:id||'ticket'+(++seq),title,url,at,lead,platform,
       early:lead?'pending':'off',sale:'pending',read:true}];
     }else{
      assert.equal(id,items[0].id);
      if(action==='ack')items[0].read=true;
      else{assert.equal(action,'delete');items=[]}
     }
    }else assert.equal(req.method(),'GET');
    return route.fulfill({json:{now:now(),items,upcoming}});
   }
   const file=url.pathname==='/'?'index.html':url.pathname.slice(1);
   if(req.method()!=='GET'||!/^([a-z0-9_-]+\.(js|css|svg)|index\.html)$/.test(file)){
    errors.push('Unexpected request '+url.pathname);return route.abort();
   }
   return route.fulfill({path:path.join(__dirname,'..','web','static',file)});
  });
  const byAction=name=>page.locator('#tickets [data-ticket="'+name+'"]');
  const shot=async name=>{
   if(process.env.SHOTS)await page.screenshot({path:path.join(process.env.SHOTS,'ticket-'+name+'.png'),fullPage:true});
  };
  async function checkWidths(scene){
   for(const width of [320,390,1280]){
    await page.setViewportSize({width,height:860});
    const overflow=await page.evaluate(()=>[document.documentElement,...document.querySelectorAll('dialog[open]')]
     .filter(el=>el.scrollWidth>el.clientWidth+1).map(el=>[el.id||'document',el.scrollWidth,el.clientWidth]));
    assert.deepEqual(overflow,[],scene+' at '+width+'px');
    if(width!==390)await shot(scene+'-'+width);
   }
  }
  async function post(button){
   const response=page.waitForResponse(r=>r.url()===origin+'/api/tickets'&&r.request().method()==='POST');
   await button.click();
   assert.equal((await response).status(),200);
  }
  await page.goto(origin+'/');
  await page.locator('#ticketNav').click();
  await page.locator('#tickets').waitFor();
  const heading=page.getByRole('heading',{name:'开售提醒',level:1,exact:true});
  await heading.waitFor();
  assert.equal(await page.locator('h1:visible').count(),1);
  await page.locator('#ticketNew').click();
  await page.locator('#ticketForm').waitFor();
  assert.equal(await page.inputValue('#ticketLead'),'10');
  const date=new Date((now()+2*86400)*1000).toISOString().slice(0,10);
  const at=Date.parse(date+'T09:36:00+08:00')/1000;
  const title='周末音乐会 · 深圳站', link='https://detail.damai.cn/item.htm?id=123456';
  await page.fill('#ticketTitle',title);
  await page.fill('#ticketUrl',link);
  await page.fill('#ticketDate',date);
  await page.fill('#ticketTime','09:36');
  await page.selectOption('#ticketLead','5');
  await checkWidths('form');
  await post(page.locator('#ticketSave'));
  await page.locator('#ticketForm').waitFor({state:'hidden'});
  assert.deepEqual(actions[0],{action:'save',title,url:link,at,lead:5});
  await byAction('countdown').waitFor();
  assert.equal(await byAction('open').getAttribute('href'),link);
  const previous=await byAction('countdown').innerText();
  await page.waitForFunction(before=>document.querySelector('#tickets [data-ticket=countdown]')?.innerText!==before,previous);
  await checkWidths('list');
  await page.reload();
  await byAction('edit').click();
  assert.equal(await page.inputValue('#ticketDate'),date);
  assert.equal((await page.inputValue('#ticketTime')).slice(0,5),'09:36');
  assert.equal(await page.inputValue('#ticketLead'),'5');
  const movie='https://www.taopiaopiao.com/showDetail.htm?showId=456';
  await page.fill('#ticketTitle','电影预售 · 北京');
  await page.fill('#ticketUrl',movie);
  await page.selectOption('#ticketLead','0');
  await post(page.locator('#ticketSave'));
  await page.locator('#ticketForm').waitFor({state:'hidden'});
  assert.deepEqual(actions[1],{action:'save',id:'ticket1',title:'电影预售 · 北京',url:movie,at,lead:0});
  assert.equal(await byAction('open').getAttribute('href'),movie);
  assert(await byAction('ack').isHidden());
  offset=at+15-Date.now()/1000;
  items[0].sale='sent';items[0].read=false;
  await page.reload();
  await byAction('ack').waitFor();
  await checkWidths('due');
  await post(byAction('ack'));
  await byAction('ack').waitFor({state:'hidden'});
  assert(items[0].read);
  await byAction('delete').click();
  await post(page.locator('#ticketRemove'));
  await byAction('open').waitFor({state:'hidden'});
  assert.deepEqual(actions.map(a=>a.action),['save','save','ack','delete']);
  assert.deepEqual(lookups,[]);
  offset=0;
  upcoming=[sample];
  await page.reload();
  const use=page.locator('[data-use-ticket]');
  await use.waitFor();
  assert.equal(await page.locator('.found-event em').count(),0);
  assert.equal(await page.locator('.found-event h3').textContent(),sample.title);
  assert.equal(await page.locator('.found-source a').first().getAttribute('href'),sample.url);
  await checkWidths('lookup');
  assert.deepEqual(lookups,[]);
  const search=async (q,m)=>{
   mode=m;
   await page.fill('#ticketQuery',q);
   await page.press('#ticketQuery','Enter');
   await page.waitForFunction(()=>!document.querySelector('#ticketFind').disabled);
  };
  await search('上海 音乐会','');
  assert.deepEqual(lookups,['上海 音乐会']);
  mode='changed';
  await use.click();
  await page.locator('#ticketForm').waitFor();
  const changed=new Date((sample.at+3600+28800)*1000).toISOString();
  assert.equal(await page.inputValue('#ticketTime'),changed.slice(11,16));
  assert.equal(await page.inputValue('#ticketDate'),changed.slice(0,10));
  assert.equal(await page.inputValue('#ticketUrl'),sample.url);
  assert.match(await page.innerText('#ticketImport'),/有变化/);
  assert.equal(lookups.at(-1),sample.url);
  await page.locator('#ticketForm .ticket-cancel').click();
  for(const m of ['pending','past','error']){
   await search('演出',m==='error'?'':m);
   mode=m;
   await use.click();
   await page.locator('#ticketForm').waitFor();
   assert.equal(await page.inputValue('#ticketTime'),'');
   assert.equal(await page.inputValue('#ticketDate'),'');
   await page.locator('#ticketForm .ticket-cancel').click();
  }
  await search('其他场次','none');
  assert.match(await page.innerText('#ticketFindNote'),/没有匹配/);
  await search('读取失败','error');
  assert.match(await page.innerText('#ticketFindNote'),/未能读取/);
  await page.click('#ticketBack');
  await use.waitFor();
  assert.equal(actions.length,4,'discovery must not save');
  mode='';
  await use.click();
  await page.locator('#ticketForm').waitFor();
  await post(page.locator('#ticketSave'));
  await byAction('open').waitFor();
  assert.deepEqual(actions.at(-1),{action:'save',title:sample.title,url:sample.url,at:sample.at,lead:10});
  assert(await page.locator('#ticketResults').isHidden());
  state.local=false;
  delete state.wechat;
  await page.reload();
  await page.locator('.wire.online').waitFor();
  assert(await page.locator('#ticketNav').isHidden());
  assert(await page.locator('#tickets').isHidden());
  assert.deepEqual(errors,[]);
  assert.equal(context.pages().length,1);
  console.log('PASS isolated ticket UI, UTC+8, local-only, 320/390/1280px');
 }finally{await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1});
