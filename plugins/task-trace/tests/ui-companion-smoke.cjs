'use strict';

// Isolated HTTP fixture for the standalone component. No user service or data.
const assert=require('node:assert/strict');
const http=require('node:http');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const html=fs.readFileSync(path.join(__dirname,'../public/companion.html'),'utf8');
const now='2026-10-18T10:00:00.000Z';
const makeTask=(id,title,project)=>({id,title,title_source:'ai',tag:'讨论决策中',project,cwd:project,summary:'确认外部组件的任务恢复体验。',status:'正在接入自动采集。',notes:'',topic_suggestion:null,revision:1,created_at:now,updated_at:now,runtime_state:'running',last_event_at:now,summary_state:'not_summarized',summary_error:null,nodes:[],unread_count:0});
const tasks=[makeTask('task-one','等待归纳的任务','/projects/one'),makeTask('task-two','已经归纳的任务','/projects/two')];
tasks[1].summary_state='ready';tasks[1].runtime_state='completed';
tasks[0].nodes=[{id:'node-one',summary:'两轮普通进展',kind:'progress',pinned:false,created_at:now,sources:[{id:'source-one',turn_id:'1',chat_id:'chat-one',url:'https://example.com/source',excerpt:'第一轮原文',read:false,created_at:now},{id:'source-two',turn_id:'2',chat_id:'chat-one',url:'javascript:alert(1)',excerpt:'<img src=x onerror="alert(1)">',read:false,created_at:now}]}];tasks[0].unread_count=2;
const fixture={tasks,capture:{enabled:true,scope:'all',roots:[],configured:true,last_event_at:null,hook_count:4,received_count:0,pending_count:0,trust:'untrusted'},ai:{enabled:true,available:true,running:false,pending:0,error:null},revision:1,failNext:null,offline:false,calls:[],summarized:[]};
const clone=v=>JSON.parse(JSON.stringify(v));
const touch=task=>{task.revision++;task.unread_count=task.nodes.flatMap(n=>n.sources).filter(s=>!s.read).length;fixture.revision++;};
function tool(name,args){
  fixture.calls.push({name,args});
  if(fixture.failNext===name){fixture.failNext=null;return {isError:true,content:[{type:'text',text:'模拟保存失败'}]};}
  const task=tasks.find(t=>t.id===args.task_id);if(!task)throw Error('Task missing');
  if(name==='task_update'){Object.assign(task,args);delete task.task_id;if(Object.hasOwn(args,'title'))task.title_source='user';touch(task);}
  else if(name==='task_mark_read'){task.nodes.forEach(n=>n.sources.forEach(s=>{if(args.source_ids.includes(s.id))s.read=true;}));touch(task);}
  else if(name==='task_pin_node'){task.nodes.find(n=>n.id===args.node_id).pinned=args.pinned;touch(task);}
  else if(name==='task_resolve_topic'){if(args.accept){task.title=task.topic_suggestion.title;task.title_source='user';}task.topic_suggestion=null;touch(task);}
  else if(name!=='task_get')throw Error('Unexpected tool '+name);
  return {structuredContent:{task:clone(task)}};
}
const server=http.createServer(async(req,res)=>{
  try{
    const send=(data,status=200)=>{res.writeHead(status,{'Content-Type':'application/json'});res.end(JSON.stringify(data));};
    if(req.method==='GET'){
      if(req.url==='/api/health')return send({service:'task-trace',version:'0.2.0'});
      if(req.url==='/api/state'){if(fixture.offline)return send({error:'模拟服务断开'},503);return send({tasks:clone(tasks),capture:clone(fixture.capture),ai:clone(fixture.ai),revision:String(fixture.revision)});}
      if(req.url==='/api/settings')return send({capture:clone(fixture.capture),ai:clone(fixture.ai)});
      res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'});return res.end(html);
    }
    assert.equal(req.headers['content-type'],'application/json');let body='';for await(const part of req)body+=part;const args=JSON.parse(body);
    if(req.url==='/api/call')return send(tool(args.name,args.arguments));
    if(req.url==='/api/settings'){Object.assign(fixture.capture,args.capture);Object.assign(fixture.ai,args.ai);fixture.revision++;return send({capture:clone(fixture.capture),ai:clone(fixture.ai)});}
    if(req.url==='/api/summarize'){fixture.summarized.push(args.task_id);fixture.ai.pending++;return send({queued:true});}
    return send({error:'Unknown endpoint'},404);
  }catch(error){res.writeHead(500,{'Content-Type':'application/json'});res.end(JSON.stringify({error:error.message}));}
});

(async()=>{
  new Function(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));let browser;
  try{
    browser=await chromium.launch({headless:true,...(process.env.PLAYWRIGHT_CHANNEL?{channel:process.env.PLAYWRIGHT_CHANNEL}:{})});
    const page=await browser.newPage({viewport:{width:1100,height:1000}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
    const base='http://127.0.0.1:'+server.address().port;
    await page.goto(base+'/#task=task-two');
    await page.locator('#detail h2').filter({hasText:'已经归纳的任务'}).waitFor();
    assert.equal(await page.locator('#connection').textContent(),'本地服务已连接');
    assert.equal(await page.locator('#capture-status').textContent(),'等待 Hooks 审核');
    assert.equal(await page.locator('#trust-notice').isVisible(),true);
    assert.match(await page.locator('.topic-origin').textContent(),/AI 主题/);
    await page.evaluate(()=>location.hash='task=task-one');
    await page.locator('#detail h2').filter({hasText:'等待归纳的任务'}).waitFor();
    assert.match(await page.locator('.topic-origin').textContent(),/临时主题.*待归纳/);
    assert.equal(await page.locator('#detail input,#detail textarea').count(),0,'reading mode must not show an edit form');
    for(const [runtime,label] of [['ready','等待输入'],['awaiting_user','本轮完成，等待继续'],['interrupted','本轮已中断']]){
      tasks[0].runtime_state=runtime;await page.locator('#refresh').click();
      await page.locator('[data-select=task-one] .task-runtime').filter({hasText:label}).waitFor();
      assert.match(await page.locator('.detail-meta').textContent(),new RegExp(label));
    }
    for(const [trust,label] of [['mixed','等待 Hooks 审核'],['disabled','Hooks 已停用'],['unknown','Hooks 状态未知']]){
      fixture.capture.trust=trust;fixture.capture.last_event_at=now;await page.locator('#refresh').click();
      await page.locator('#capture-status').filter({hasText:label}).waitFor();
      assert.equal(await page.locator('#capture-dot').getAttribute('class'),'status-dot');
      assert.equal(await page.locator('#trust-notice').isVisible(),trust==='mixed');
    }
    fixture.capture.configured=false;await page.locator('#refresh').click();
    await page.locator('#capture-status').filter({hasText:'Hooks 尚未配置'}).waitFor();
    fixture.capture.configured=true;fixture.capture.last_event_at=null;fixture.capture.trust='untrusted';
    await page.locator('#project-filter').selectOption('/projects/two');
    await page.locator('#detail h2').filter({hasText:'已经归纳的任务'}).waitFor();
    assert.equal(await page.locator('.task-item').count(),1);
    await page.locator('#project-filter').selectOption('');await page.locator('[data-select=task-one]').click();
    await page.locator('#detail h2').filter({hasText:'等待归纳的任务'}).waitFor();

    await page.locator('[data-action=edit][data-field=notes]').click();
    await page.locator('#edit-notes').fill('刷新和切换后应保留的草稿');
    fixture.capture.trust='trusted';fixture.capture.last_event_at=now;fixture.capture.received_count=2;tasks[0].status='后台新到的状态';touch(tasks[0]);
    await page.locator('#capture-status').filter({hasText:'已收到事件'}).waitFor({timeout:8000});
    assert.equal(await page.locator('#edit-notes').inputValue(),'刷新和切换后应保留的草稿','automatic refresh must preserve drafts');
    assert.equal(await page.locator('#trust-notice').isVisible(),false);
    await page.locator('[data-select=task-two]').click();await page.locator('#detail h2').filter({hasText:'已经归纳的任务'}).waitFor();
    await page.locator('[data-select=task-one]').click();await page.locator('#edit-notes').waitFor();
    assert.equal(await page.locator('#edit-notes').inputValue(),'刷新和切换后应保留的草稿');
    fixture.failNext='task_update';await page.locator('[data-edit-form=notes] button[type=submit]').click();
    await page.locator('#action-error').filter({hasText:'模拟保存失败'}).waitFor();
    assert.equal(tasks[0].notes,'');assert.equal(await page.locator('#edit-notes').inputValue(),'刷新和切换后应保留的草稿');
    await page.locator('[data-edit-form=notes] button[type=submit]').click();await page.locator('#edit-notes').waitFor({state:'hidden'});
    assert.equal(tasks[0].notes,'刷新和切换后应保留的草稿');

    await page.locator('[data-action=toggle-node]').click();assert.equal(tasks[0].unread_count,2,'expansion must not mark read');
    assert.equal(await page.locator('.source-item img').count(),0);assert.equal(await page.locator('.source-item a').count(),1);
    await page.locator('[data-action=read-source][data-source=source-one]').click();
    await page.locator('.node-meta .unread-badge').filter({hasText:'1 条未读'}).waitFor();
    assert.equal(tasks[0].nodes[0].sources[1].read,false);
    tasks[0].nodes[0].sources[0].excerpt+='\n本轮新增回答';tasks[0].nodes[0].sources[0].read=false;touch(tasks[0]);
    await page.locator('#refresh').click();await page.locator('[data-action=read-source][data-source=source-one]').waitFor();
    assert.match(await page.locator('.node-meta .unread-badge').textContent(),/2 条未读/,'new content in an existing source becomes unread again');
    assert.match(await page.locator('.source-item').first().textContent(),/本轮新增回答/);
    await page.locator('[data-action=pin]').click();await page.locator('.node.permanent').waitFor();
    tasks[0].topic_suggestion={title:'新的主题建议',reason:'范围变化'};touch(tasks[0]);await page.locator('#refresh').click();
    await page.locator('[data-action=reject-topic]').click();await page.locator('.suggestion').waitFor({state:'hidden'});assert.equal(tasks[0].title,'等待归纳的任务');
    tasks[0].topic_suggestion={title:'用户采用的新主题',reason:'范围已确认'};touch(tasks[0]);await page.locator('#refresh').click();
    await page.locator('[data-action=accept-topic]').click();await page.locator('#detail h2').filter({hasText:'用户采用的新主题'}).waitFor();

    await page.locator('#settings-toggle').click();assert.match(await page.locator('#settings').textContent(),/本机 Codex 额度/);
    await page.locator('#capture-scope').selectOption('projects');await page.locator('#capture-roots').fill('/projects/one\n/projects/two');
    await page.locator('#ai-enabled').uncheck();await page.locator('#settings button[type=submit]').click();
    await page.locator('#settings-status').filter({hasText:'设置已保存'}).waitFor();assert.equal(fixture.ai.enabled,false);assert.deepEqual(fixture.capture.roots,['/projects/one','/projects/two']);
    assert.equal(await page.locator('[data-action=summarize]').isDisabled(),false,'manual summarize works with automatic mode disabled');
    await page.locator('[data-action=summarize]').click();await page.locator('#notice').filter({hasText:'已加入 AI 归纳队列'}).waitFor();assert.deepEqual(fixture.summarized,['task-one']);
    fixture.ai.running=1;await page.locator('#refresh').click();
    await page.locator('#ai-status').filter({hasText:'正在归纳（自动已停用）'}).waitFor();
    fixture.ai.running=0;
    await page.locator('[data-action=edit][data-field=notes]').click();await page.locator('#edit-notes').fill('归纳状态变化不应丢弃这条草稿');
    const revisionBeforeStateChanges=tasks[0].revision,getsBeforeStateChanges=fixture.calls.filter(c=>c.name==='task_get').length;
    tasks[0].summary_state='error';tasks[0].summary_error='模型归纳失败测试';
    await page.locator('#detail .error').filter({hasText:'模型归纳失败测试'}).waitFor({timeout:8000});
    assert.equal(tasks[0].revision,revisionBeforeStateChanges,'summary job state changes do not alter task revision');
    assert.equal(fixture.calls.filter(c=>c.name==='task_get').length,getsBeforeStateChanges,'detail job metadata updates without fetching a new task revision');
    assert.equal(await page.locator('#edit-notes').inputValue(),'归纳状态变化不应丢弃这条草稿');
    tasks[0].summary_state='running';tasks[0].summary_error=null;
    await page.locator('#detail .error').waitFor({state:'hidden',timeout:8000});
    assert.match(await page.locator('[data-select=task-one] .task-runtime').textContent(),/正在归纳/);
    assert.equal(await page.locator('#edit-notes').inputValue(),'归纳状态变化不应丢弃这条草稿');
    await page.locator('[data-action=cancel-edit][data-field=notes]').click();
    await page.locator('#settings-cancel').click();
    for(const width of [1100,736,320]){await page.setViewportSize({width,height:1000});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,'overflow at '+width);}
    fixture.offline=true;await page.locator('#refresh').click();await page.locator('#connection-error').waitFor({state:'visible'});
    assert.equal(await page.locator('#connection').textContent(),'连接已断开');assert.equal(await page.locator('[data-action=summarize]').isDisabled(),true);
    fixture.offline=false;await page.locator('#refresh').click();await page.locator('#connection-error').waitFor({state:'hidden'});
    assert.equal(await page.locator('#connection').textContent(),'本地服务已连接');assert.deepEqual(errors,[]);
    console.log('PASS: standalone HTTP component; hash routing/project filter; Hooks trust; temporary/AI topic distinction; auto-refresh draft preservation; local edits/retry; read isolation/pin; safe sources; settings/manual AI; 1100/736/320px; disconnect/reconnect.');
  }finally{if(browser)await browser.close();await new Promise(resolve=>server.close(resolve));}
})().catch(error=>{console.error(error);process.exitCode=1;});
