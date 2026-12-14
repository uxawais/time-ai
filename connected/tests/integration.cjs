const {chromium}=require("playwright");
const {strict:assert}=require("node:assert");
const {mkdtempSync,readFileSync,writeFileSync}=require("node:fs");
const {join,resolve}=require("node:path");
const {tmpdir}=require("node:os");
const {spawn,execFileSync}=require("node:child_process");
const {once}=require("node:events");
const root=resolve(__dirname,".."), temp=mkdtempSync(join(tmpdir(),"tracker-e2e-"));
const python=process.env.PYTHON || "python3";
const py=(...args)=>execFileSync(python,args,{cwd:root,encoding:"utf-8"});
const db=join(temp,"db");
let proc,browser,revision;
const headers={"X-Tracker":"1"};
const call=(name,args={})=>{
  const request={jsonrpc:"2.0",method:"tools/call",id:1,params:{name,arguments:name==="read_tracker"?args:{revision,...args}}};
  const response=JSON.parse(execFileSync(python,["mcp_tracker.py",db],{cwd:root,input:JSON.stringify(request)+"\n",encoding:"utf8"}));
  assert.equal(response.result.isError,false,JSON.stringify(response));
  const result=response.result.structuredContent;
  revision=result.revision;
  return result;
};
async function run() {
  const now=new Date();
  now.setSeconds(30,0);
  const date=(offset)=>{const d=new Date(now);d.setDate(d.getDate()+offset);return [d.getFullYear(),d.getMonth()+1,d.getDate()].map(n=>String(n).padStart(2,'0')).join('-')};
  const task=(name,id,ms,done=false)=>({name,id,ms,done});
  const state={version:1,days:{
    [date(0)]:[task('Content Creation','a',5421999),task('My Website','b',150000),task('Planning','c',0)],
    [date(-1)]:[task('Review ✨','a',300123,true),task('Design','z',1800000)],
    [date(-8)]:[task('Old project','a',60000,true)],
    [date(-91)]:[],[date(2)]:[task('Future','future',0)]
  },running:null};
  browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||"/usr/bin/chromium"});
  const ctx=await browser.newContext({viewport:{width:1440,height:1107}});
  const errors=[];
  const page=await ctx.newPage();
  page.on('pageerror',e=>errors.push(String(e)));
  await page.clock.setFixedTime(now);
  const old="http://localhost:3020/";
  await page.route(old,r=>r.fulfill({path:join(root,"../Daily-Tracker.html"),contentType:"text/html"}));
  await page.goto(old);
  await page.evaluate(obj=>localStorage.setItem('daily-tracker.v1',JSON.stringify(obj)),state);
  await page.reload();
  const capture=async label=>{
    await page.waitForSelector('.row');
    await page.evaluate(()=>document.fonts.ready);
    await page.mouse.move(0,0);
    await page.waitForTimeout(220);
    return page.screenshot({path:join(temp,label+'.png'),animations:'disabled'});
  };
  const before=await capture('before');
  await page.click("#backups");
  const wait=page.waitForEvent("download");
  await page.click("#export");
  const backup=join(temp,"old.json");
  await (await wait).saveAs(backup);
  assert.deepEqual(JSON.parse(readFileSync(backup)),state);
  py("-c","from storage import Store; import sys; print(Store(sys.argv[1]).migrate(sys.argv[2]))",db,backup);
  proc=spawn(python,['web.py','--port','0','--data',db],{cwd:root,stdio:['ignore','pipe','inherit']});
  const url=String((await once(proc.stdout,"data"))[0]).trim();
  const get=async()=> (await fetch(url+'state',{headers})).json();
  const saved=async()=>{for (let i=0;i<100;i++){
    if(!await page.evaluate(()=>document.querySelector('#storage-warning').hidden))throw Error(await page.textContent("#storage-warning"));
    if((await get()).revision>revision) return;
    await page.waitForTimeout(25);
  }throw Error("No write")};
  assert.deepEqual((await get()).state,state);
  assert.equal((await fetch(url+'state')).status,403);
  assert.equal((await fetch(url+'state',{headers:{...headers,Origin:"https://unexpected.org"}})).status,403);
  await page.goto(url);
  const after=await capture("after");
  assert(before.equals(after),"UI changed: "+temp);
  console.log("Export → normalized SQLite → original UI matched every record and pixel",temp);
  const yesterday=call("read_tracker",{day:"yesterday"});
  assert.equal(yesterday.total_ms,2100123);
  assert.equal(yesterday.days[0].completed,1);
  const stale=await get();
  const uid=call("add_task",{name:"Follow up",day:"today"}).task.id;
  assert.equal((await fetch(url+'state',{method:'POST',body:JSON.stringify(stale),headers:{...headers,'Content-Type':'application/json'}})).status,409);
  await page.locator('.task-name',{hasText:'Follow up'}).waitFor({timeout:5000});
  assert.equal(call("add_task",{name:"Follow up"}).created,false);
  call("start_timer",{id:uid});
  await page.locator(".running .reset").waitFor({timeout:5000});
  assert.equal(await page.textContent("#active-name"),"Follow up");
  await page.clock.setFixedTime(new Date(Date.now()+3000));
  await page.click('#pause');
  await saved();
  let report=call('read_tracker');
  assert.equal(report.current,null);
  assert(report.days[0].tasks.at(-1).ms>0);
  await page.click(".row:last-child .reset");
  await page.click("#confirm-action");
  await saved();
  assert.equal(call("read_tracker").days[0].tasks.at(-1).ms,0);
  call("set_completion",{id:uid,done:true});
  await page.waitForSelector('.row:last-child.done',{timeout:5000});
  await page.click('#add');
  await page.fill('#names','Created in browser');
  await page.click('#submit-plan');
  await saved();
  assert.equal(call('read_tracker').days[0].tasks.at(-1).name,"Created in browser");
  await page.reload();
  await page.waitForSelector('.row:nth-child(5)');
  assert.equal((await get()).state.days[date(-8)][0].ms,60000);
  assert.deepEqual(errors,[]);
  console.log("Browser ⇄ MCP sync, resets, stale-write protection, history and reload passed");
}
run().catch(err=>{console.error(err);process.exitCode=1}).finally(async()=>{proc?.kill();await browser?.close()});
