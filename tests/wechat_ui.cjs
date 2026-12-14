// Offline UI test: fulfill every request in the browser. No board or network.
const {chromium}=require('playwright');
const assert=require('node:assert/strict'), path=require('node:path');
(async()=>{
 const browser=await chromium.launch({channel:process.env.PW_BROWSER||'chrome',headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1280,height:900},serviceWorkers:'block'});
  page.setDefaultTimeout(4000);
  const errors=[],actions=[];
  const state={connected:true,local:true,pending:0,lastSeen:1000,now:1000,busy:false,ms:2000,live:2,fail:0,events:[],jobs:{github:{},requests:{}},status:'none',release:'v1.0',wechat:{state:'off',result:'none',code:0}};
  page.on('pageerror',e=>errors.push(e.message));
  const addr='http://127.0.0.1:18096';
  await page.route('**/*',async route=>{
   const req=route.request(),url=new URL(req.url());
   if(url.origin!==addr){errors.push('Unexpected nonlocal request');return route.abort()}
   if(url.pathname==='/api/state')return route.fulfill({json:state});
   if(url.pathname==='/api/tickets'&&req.method()==='GET')return route.fulfill({json:{now:Date.now()/1000,items:[]}});
   if(url.pathname==='/api/wechat'){
    const {action,token}=req.postDataJSON();
    assert.equal(req.method(),'POST');
    assert.equal(req.headers()['x-pw'],'1');
    if(action==='set')assert.equal(token,'demo_only_test_token');else assert.equal(token,undefined);
    actions.push(action);
    state.wechat={state:({set:'ready',test:'sending',enable:'on',disable:'ready',clear:'off'})[action],result:'none',code:0};
    return route.fulfill({json:{ok:true}})
   }
   if(!['/','/app.js','/style.css','/studio.js','/cat.svg','/tickets.css','/tickets.js'].includes(url.pathname)){
    errors.push('Unexpected endpoint');return route.abort()
   }
   return route.fulfill({path:path.join(__dirname,'..','web','static',url.pathname==='/'?'index.html':url.pathname.slice(1))});
  });
  await page.goto(addr+'/');
  await page.locator('#wxOpen').click();
  const button=a=>page.locator('[data-wx="'+a+'"]');
  const shot=async name=>{if(process.env.SHOTS)await page.locator('#wx').screenshot({path:path.join(process.env.SHOTS,name+'.png')})};
  const refresh=()=>page.evaluate(()=>refresh());
  assert(await button('set').isDisabled());
  assert(await button('test').isHidden());
  await shot('initial');
  for(const width of [320,390,834,1440]){
   await page.setViewportSize({width,height:820});
   assert(await page.evaluate(()=>document.body.scrollWidth<=innerWidth && document.querySelector('#wx').scrollWidth<=document.querySelector('#wx').clientWidth+1));
   if(width===320)await shot('phone')
  }
  await page.fill('#wxToken','bad');
  await button('set').click();
  assert.match(await page.innerText('#wxError'),/令牌/);
  await page.fill('#wxToken','demo_only_test_token');
  await page.keyboard.press('Escape');
  await page.locator('#wxOpen').click();
  assert.equal(await page.inputValue('#wxToken'),'');
  await page.fill('#wxToken','demo_only_test_token');
  await button('set').click();
  await button('test').waitFor();
  assert.equal(await page.inputValue('#wxToken'),'');
  assert.deepEqual(actions,['set']);
  await shot('preview');
  state.demo=true;await refresh();assert(await button('test').isDisabled());
  state.demo=false;await refresh();
  await button('test').click();
  await page.getByText('正在通过 4G 提交消息…',{exact:true}).waitFor();
  assert(await button('enable').isHidden());
  state.wechat={state:'ready',result:'rejected',code:903};await refresh();
  await page.getByText(/令牌无效/).waitFor();assert(await button('enable').isHidden());
  await button('test').click();
  await page.getByText('正在通过 4G 提交消息…',{exact:true}).waitFor();
  state.wechat={state:'wait',result:'accepted',code:200};await refresh();
  await button('enable').waitFor();await shot('wait');
  assert.deepEqual(actions,['set','test','test']);
  await button('enable').click();
  await button('disable').waitFor();await button('disable').click();
  await button('test').waitFor();await button('clear').click();
  await button('set').waitFor();
  assert.deepEqual(actions,['set','test','test','enable','disable','clear']);
  state.local=false;delete state.wechat;await refresh();
  assert(await page.locator('#wxOpen').isHidden()&&await page.locator('#wx').isHidden());
  assert.deepEqual(errors,[]);
  console.log('PASS isolated WeChat UI, mock transport only')
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
