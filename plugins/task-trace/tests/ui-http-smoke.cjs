'use strict';

// Real HTTP/SQLite smoke test. Always uses a new temporary data directory and
// stops its own preview process; it never connects to the user's live service.
const assert=require('node:assert/strict');
const fs=require('node:fs/promises');
const os=require('node:os');
const path=require('node:path');
const {spawn}=require('node:child_process');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const project=path.join(__dirname,'..');

async function startPreview(dataDir){
  const child=spawn(process.env.PYTHON||'python3',[path.join(project,'preview.py'),'--data-dir',dataDir,'--port','0'],{cwd:project,stdio:['ignore','pipe','pipe']});
  let stderr='';child.stderr.on('data',data=>stderr+=data);
  const url=await new Promise((resolve,reject)=>{
    let output='';const timeout=setTimeout(()=>{child.kill();reject(new Error('Preview startup timed out: '+stderr));},10000);
    child.stdout.on('data',data=>{output+=data;const line=output.split('\n')[0];try{const info=JSON.parse(line);if(info.service==='task-trace'&&info.url){clearTimeout(timeout);resolve(info.url);}}catch{}});
    child.once('error',error=>{clearTimeout(timeout);reject(error);});
    child.once('exit',code=>{clearTimeout(timeout);reject(new Error('Preview exited '+code+': '+stderr));});
  });
  return {child,url};
}
async function stopPreview(preview){
  if(!preview||preview.child.exitCode!==null)return;
  await new Promise(resolve=>{preview.child.once('exit',resolve);preview.child.kill('SIGTERM');});
}
async function tool(page,name,args={}){
  const result=await page.evaluate(async ({name,args})=>{
    const response=await fetch('/api/call',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name,arguments:args})});
    if(!response.ok)throw Error('HTTP '+response.status);
    return response.json();
  },{name,args});
  assert.notEqual(result.isError,true,JSON.stringify(result));
  return result.structuredContent;
}

(async()=>{
  const dataDir=await fs.mkdtemp(path.join(os.tmpdir(),'task-trace-ui-http-'));
  let preview,browser;
  try{
    preview=await startPreview(dataDir);
    browser=await chromium.launch({headless:true,...(process.env.PLAYWRIGHT_CHANNEL?{channel:process.env.PLAYWRIGHT_CHANNEL}:{})});
    const page=await browser.newPage({viewport:{width:736,height:1000}});
    const errors=[];page.on('pageerror',error=>errors.push(error.message));
    await page.goto(preview.url);
    await page.locator('#empty').waitFor({state:'visible'});
    assert.equal(await page.locator('#connection').textContent(),'本地服务');
    await page.locator('#new-task').click();
    await page.locator('#create-title').fill('HTTP 持久化测试');
    await page.locator('#create-form button[type=submit]').click();
    await page.locator('#task-view').waitFor({state:'visible'});
    await page.locator('#save-status').filter({hasText:'已保存'}).waitFor();
    const initial=(await tool(page,'task_list')).tasks;
    assert.equal(initial.length,1);
    const taskId=initial[0].id;
    assert.equal(initial[0].title_source,'user','UI-created titles are human-authored');
    await page.locator('#title').fill('已保存的人工主题');
    await page.locator('#tag').fill('自定义验证标签');
    await page.locator('#summary').fill('验证实际 HTTP 服务和 SQLite 的一致性。');
    await page.locator('#status').fill('正在验证恢复与已读状态。');
    await page.locator('#notes').fill('服务重启后，这条便签应该仍然存在。');
    await page.locator('#save').click();
    await page.locator('#notice').filter({hasText:'修改已保存到任务服务。'}).waitFor();
    await page.reload();
    await page.locator('#task-view').waitFor({state:'visible'});
    assert.equal(await page.locator('#title').inputValue(),'已保存的人工主题');
    assert.equal(await page.locator('#tag').inputValue(),'自定义验证标签');
    assert.equal(await page.locator('#notes').inputValue(),'服务重启后，这条便签应该仍然存在。');

    await tool(page,'task_record_progress',{task_id:taskId,event_key:'http-round-1',summary:'第一轮进展',kind:'progress',source:{chat_id:'http-test-chat',turn_id:'1',url:'https://example.com/original',excerpt:'第一轮原文。'}});
    let current=(await tool(page,'task_record_progress',{task_id:taskId,event_key:'http-round-2',summary:'第二轮进展',kind:'progress',source:{chat_id:'http-test-chat',turn_id:'2',excerpt:'第二轮原文。'}})).task;
    current=(await tool(page,'task_merge_progress',{task_id:taskId,node_ids:current.nodes.map(n=>n.id),summary:'两轮进展已合并'})).task;
    const mergedId=current.nodes[0].id;
    const firstSourceId=current.nodes[0].sources[0].id;
    const secondSourceId=current.nodes[0].sources[1].id;
    await page.locator('#refresh').click();
    await page.locator('[data-action=toggle]').click();
    assert.equal(await page.locator('.source-item').count(),2);
    assert.equal(await page.locator('#unread-count').textContent(),'2 条未读');
    await page.locator('[data-action=read-source][data-source="'+firstSourceId+'"]').click();
    await page.locator('#unread-count').filter({hasText:'1 条未读'}).waitFor();
    current=(await tool(page,'task_get',{task_id:taskId})).task;
    assert.equal(current.nodes[0].sources.find(s=>s.id===firstSourceId).read,true);
    assert.equal(current.nodes[0].sources.find(s=>s.id===secondSourceId).read,false);
    await page.locator('[data-action=pin][data-id="'+mergedId+'"]').click();
    await page.locator('.node.permanent').waitFor();
    await page.reload();
    await page.locator('#task-view').waitFor({state:'visible'});
    assert.equal(await page.locator('#unread-count').textContent(),'1 条未读');
    assert.equal(await page.locator('.node.permanent').count(),1);
    await page.locator('[data-action=toggle]').click();
    assert.equal(await page.locator('[data-action=read-source]').count(),1);
    assert.equal(await page.locator('.source-actions a').getAttribute('href'),'https://example.com/original');
    for(const width of [736,320]){await page.setViewportSize({width,height:1000});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,'HTTP layout overflow '+width);}

    await stopPreview(preview);preview=null;
    preview=await startPreview(dataDir);
    await page.goto(preview.url);
    await page.locator('#task-view').waitFor({state:'visible'});
    current=(await tool(page,'task_get',{task_id:taskId})).task;
    assert.equal(current.title,'已保存的人工主题');
    assert.equal(current.notes,'服务重启后，这条便签应该仍然存在。');
    assert.equal(current.unread_count,1);
    assert.equal(current.nodes[0].pinned,true);
    assert.equal(current.nodes[0].sources.length,2);
    assert.equal(current.nodes[0].sources.find(s=>s.id===firstSourceId).read,true);
    assert.equal(current.nodes[0].sources.find(s=>s.id===secondSourceId).read,false);
    assert.deepEqual(errors,[]);
    console.log('PASS: real isolated HTTP/SQLite; create and human title; edit/reload; merged source read isolation; pin; 320/736px; full service restart persistence.');
  }finally{
    if(browser)await browser.close();
    await stopPreview(preview);
    await fs.rm(dataDir,{recursive:true,force:true});
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
