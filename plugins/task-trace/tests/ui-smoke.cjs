'use strict';

// Run with Playwright on NODE_PATH, or PLAYWRIGHT_MODULE pointing to its package.
// This test supplies a real iframe postMessage host; the application has no mock mode.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const app = fs.readFileSync(path.join(__dirname, '../public/app.html'), 'utf8');

const host = `<!doctype html><html><body style="margin:0"><iframe id="app" src="/app" style="width:100%;height:1500px;border:0"></iframe><script>
window.fixture = {tasks:[],calls:[],failNext:null};
const clone=value=>JSON.parse(JSON.stringify(value));
window.dispatchTool=(name,args)=>{
  fixture.calls.push({name,args});
  if(fixture.failNext===name){fixture.failNext=null;return {isError:true,content:[{type:'text',text:'测试：磁盘写入失败'}]};}
  let task=fixture.tasks.find(t=>t.id===args.task_id);
  if(name==='task_list')return {structuredContent:{tasks:clone(fixture.tasks)}};
  if(name==='task_create'){task={id:'task-'+(fixture.tasks.length+1),title:args.title,title_source:'user',tag:'',summary:'',status:'',notes:'',topic_suggestion:null,revision:1,created_at:'2026-10-18T10:00:00Z',updated_at:'2026-10-18T10:00:00Z',nodes:[],unread_count:0};fixture.tasks.push(task);}
  else if(!task)throw Error('Task missing');
  else if(name==='task_update'){Object.assign(task,args);delete task.task_id;if(args.title)task.title_source='user';}
  else if(name==='task_mark_read')task.nodes.forEach(n=>n.sources.forEach(s=>{if(args.source_ids.includes(s.id))s.read=true;}));
  else if(name==='task_pin_node')task.nodes.find(n=>n.id===args.node_id).pinned=args.pinned;
  else if(name==='task_resolve_topic'){if(args.accept)task.title=task.topic_suggestion.title;task.topic_suggestion=null;}
  else if(name!=='task_get')throw Error('Unsupported '+name);
  if(name!=='task_get')task.revision++;
  task.unread_count=task.nodes.flatMap(n=>n.sources).filter(s=>!s.read).length;
  return {structuredContent:{task:clone(task)}};
};
window.pushTask=()=>document.querySelector('iframe').contentWindow.postMessage({jsonrpc:'2.0',method:'ui/notifications/tool-result',params:{structuredContent:{task:clone(fixture.tasks[0])}}},'*');
window.addEventListener('message',event=>{
  if(event.source!==document.querySelector('iframe').contentWindow)return;
  const request=event.data;if(request?.jsonrpc!=='2.0'||request.id===undefined)return;
  try{let result;if(request.method==='ui/initialize')result={protocolVersion:'2026-01-26',hostInfo:{name:'smoke-test',version:'1'},hostCapabilities:{},hostContext:{theme:'light'}};else if(request.method==='tools/call')result=dispatchTool(request.params.name,request.params.arguments);else throw Error('Unknown RPC');event.source.postMessage({jsonrpc:'2.0',id:request.id,result},event.origin);}catch(error){event.source.postMessage({jsonrpc:'2.0',id:request.id,error:{code:-32000,message:error.message}},event.origin);}
});
</script></body></html>`;

(async () => {
  new Function(app.match(/<script>([\s\S]*?)<\/script>/)[1]);
  const server = http.createServer((req, res) => {
    res.setHeader('Content-Type', 'text/html; charset=utf-8');
    res.end(req.url === '/app' ? app : host);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  let browser;
  try {
    browser = await chromium.launch({ headless: true, ...(process.env.PLAYWRIGHT_CHANNEL ? { channel: process.env.PLAYWRIGHT_CHANNEL } : {}) });
    const page = await browser.newPage({ viewport: { width: 736, height: 1100 } });
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(`http://127.0.0.1:${server.address().port}`);
    const frame = page.frameLocator('#app');
    await frame.locator('#empty').waitFor({ state: 'visible' });
    assert.equal(await frame.locator('#connection').textContent(), 'Codex 连接');
    await frame.locator('#new-task').click();
    await frame.locator('#create-title').fill('真实任务测试');
    await frame.locator('#create-form button[type=submit]').click();
    await frame.locator('#task-view').waitFor({ state: 'visible' });
    await frame.locator('#tag').fill('准备实现');
    await frame.locator('#summary').fill('验证任务上下文的真实持久化交互。');
    await frame.locator('#notes').fill('下次先看未读来源。');
    await frame.locator('#save').click();
    await page.waitForFunction(() => fixture.tasks[0]?.notes === '下次先看未读来源。');
    assert.equal(await page.evaluate(() => fixture.tasks[0].tag), '准备实现');

    await page.evaluate(() => {
      const task=fixture.tasks[0];task.revision++;
      task.nodes=[
        {id:'decision',summary:'确认首版自用',kind:'decision',pinned:false,created_at:'2026-10-18T10:01:00Z',sources:[{id:'s1',event_key:'e1',turn_id:'1',url:'https://example.com/source',excerpt:'先供自己使用。',read:false}]},
        {id:'merged',summary:'已合并的普通进展',kind:'progress',pinned:false,created_at:'2026-10-18T10:02:00Z',sources:[{id:'s2',event_key:'e2',turn_id:'2',url:'javascript:alert(1)',excerpt:'<img src=x onerror="window.bad=true">',read:false},{id:'s3',event_key:'e3',turn_id:'3',excerpt:'另一轮进展。',read:false}]}
      ];task.unread_count=3;pushTask();
    });
    await frame.locator('[data-action=toggle][data-id=merged]').click();
    assert.equal(await frame.locator('#source-merged .source-item').count(), 2);
    assert.equal(await frame.locator('#source-merged a').count(), 0, 'unsafe URL must not become a link');
    assert.equal(await frame.locator('#source-merged img').count(), 0, 'excerpt must be text');
    await frame.locator('[data-action=read-source][data-source=s2]').click();
    await page.waitForFunction(() => fixture.tasks[0].unread_count===2);
    assert.equal(await page.evaluate(() => fixture.tasks[0].nodes[1].sources[1].read), false, 'reading one source must not read its merged peer');
    await frame.locator('[data-action=pin][data-id=merged]').click();
    await page.waitForFunction(() => fixture.tasks[0].nodes[1].pinned===true);
    assert.equal(await frame.locator('[data-node=merged]').getAttribute('class'), 'node permanent');

    await frame.locator('#title').fill('我还没保存的人工标题');
    await page.evaluate(() => {fixture.tasks[0].topic_suggestion={title:'建议的新主题',reason:'讨论范围发生变化。'};fixture.tasks[0].revision++;pushTask();});
    await frame.locator('#suggestion').waitFor({ state: 'visible' });
    assert.equal(await frame.locator('#title').inputValue(), '我还没保存的人工标题', 'host result must preserve the draft');
    await frame.locator('[data-action=reject-topic]').click();
    await frame.locator('#suggestion').waitFor({ state: 'hidden' });
    assert.equal(await frame.locator('#title').inputValue(), '我还没保存的人工标题');
    await frame.locator('#save').click();
    await page.waitForFunction(() => fixture.tasks[0].title==='我还没保存的人工标题');
    await page.evaluate(() => {fixture.tasks[0].topic_suggestion={title:'我选择接受的主题',reason:'测试采用'};fixture.tasks[0].revision++;pushTask();});
    await frame.locator('[data-action=accept-topic]').click();
    await page.waitForFunction(() => fixture.tasks[0].title==='我选择接受的主题');

    await frame.locator('#notes').fill('写入失败后仍保留的便签');
    await page.evaluate(() => fixture.failNext='task_update');
    await frame.locator('#save').click();
    await frame.locator('#error').waitFor({ state: 'visible' });
    assert.match(await frame.locator('#error').textContent(), /磁盘写入失败/);
    assert.equal(await frame.locator('#notes').inputValue(), '写入失败后仍保留的便签');
    assert.equal(await page.evaluate(() => fixture.tasks[0].notes), '下次先看未读来源。', 'failure must not fake success');
    await frame.locator('#save').click();
    await page.waitForFunction(() => fixture.tasks[0].notes==='写入失败后仍保留的便签');
    await frame.locator('[data-action=toggle][data-id=decision]').click();
    assert.equal(await frame.locator('#source-decision a').getAttribute('href'), 'https://example.com/source');

    for (const width of [736, 320]) {
      await page.setViewportSize({ width, height: 1100 });
      const appFrame=page.frames().find(f=>f.url().endsWith('/app'));
      assert.equal(await appFrame.evaluate(() => document.documentElement.scrollWidth>innerWidth), false, `overflow at ${width}px`);
    }
    await frame.locator('#new-task').click();
    await frame.locator('#create-title').fill('第二个任务');
    await frame.locator('#create-form button[type=submit]').click();
    await page.waitForFunction(() => fixture.tasks.length===2);
    await frame.locator('#task-select').selectOption('task-1');
    await page.waitForFunction(() => fixture.calls.at(-1)?.name==='task_get'&&fixture.calls.at(-1)?.args.task_id==='task-1');
    assert.equal(await frame.locator('#title').inputValue(), '我选择接受的主题');
    assert.deepEqual(errors, []);
    await page.goto('file://' + path.join(__dirname, '../public/app.html'));
    await page.locator('#disconnected').waitFor({ state:'visible' });
    assert.equal(await page.locator('#connection').textContent(), '未连接');
    assert.equal(await page.locator('#new-task').isDisabled(), true);
    console.log('PASS: MCP iframe bridge; empty/create/update/select; topic accept/reject; source read isolation; pin; safe links/text; draft preservation; failure/retry; 320/736px; disconnected state.');
  } finally {
    if(browser)await browser.close();
    await new Promise(resolve => server.close(resolve));
  }
})().catch(error => {console.error(error);process.exitCode=1;});
