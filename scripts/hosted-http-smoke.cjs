// Real gateway -> production Next.js -> Python, using only a temporary mock DB.
const {spawn}=require('node:child_process');
const {mkdtemp,rm,writeFile}=require('node:fs/promises');
const os=require('node:os');
const path=require('node:path');
const assert=require('node:assert/strict');
const {randomUUID,randomBytes}=require('node:crypto');
const {createGateway}=require('./hosted-gateway.cjs');
async function main(){
  if(!process.env.YUJIA_SMOKE_PYTHON)throw new Error('Set YUJIA_SMOKE_PYTHON to the Python executable');
  const directory=await mkdtemp(path.join(os.tmpdir(),'yujia-hosted-smoke-'));
  const stopFile=path.join(directory,'stop');
  const child=spawn(process.env.YUJIA_SMOKE_PYTHON,['-m','backend.launch','--production','--mode','mock','--stop-file',stopFile],{
    cwd:path.resolve(__dirname,'..'),env:{...process.env,YUJIA_V2_DATA_DIR:directory,PUBLIC_ORIGIN:'https://beta.example'},stdio:['ignore','pipe','pipe']
  });
  let logs='';for(const stream of [child.stdout,child.stderr])stream.on('data',b=>{logs=(logs+b.toString()).slice(-4000);});
  const password=randomBytes(24).toString('hex');
  const gateway=createGateway({username:'smoke',password,origin:'https://beta.example'});
  await new Promise(r=>gateway.listen(0,'127.0.0.1',r));
  const base=`http://127.0.0.1:${gateway.address().port}`;
  const headers={authorization:'Basic '+Buffer.from('smoke:'+password).toString('base64')};
  async function post(op,body){
    const response=await fetch(`${base}/api/chef-v2/${op}`,{method:'POST',headers:{...headers,origin:'https://beta.example','content-type':'application/json'},body:JSON.stringify(body)});
    const data=await response.json();assert.equal(response.status,200,JSON.stringify(data));return data;
  }
  try{
    let ready=false;
    for(let i=0;i<80;i++){
      if(child.exitCode!==null)throw new Error('Application exited: '+logs);
      if((await fetch(base+'/healthz')).ok){ready=true;break;}
      await new Promise(r=>setTimeout(r,250));
    }
    assert.ok(ready,'Readiness timed out: '+logs);
    assert.equal((await fetch(base+'/api/chef-v2/state')).status,401);
    assert.equal((await fetch(base+'/copilot',{headers})).status,200);
    assert.equal((await fetch(base+'/visit',{headers})).status,404);
    const created=await post('action',{type:'create_session',request_id:randomUUID()});
    const turn=await post('turn',{session_id:created.session_id,request_id:randomUUID(),text:'想做茴香味噌羊肉，這次不加奶。',images:[],web_search:false});
    const state=await (await fetch(base+'/api/chef-v2/state',{headers})).json();
    const session=state.sessions.find(s=>s.id===created.session_id);
    assert.ok(session.draft.claims.some(c=>c.text.includes('不加奶')));
    const saved=await post('action',{type:'save_dish',session_id:session.id,expected_revision:session.revision,request_id:randomUUID()});
    assert.ok(saved.dish_id);
    await post('action',{type:'rate_trace',target_id:turn.trace_id,rating:'down',comment:'合成回饋：需要更具體的步驟',feedback_revision:0,request_id:randomUUID()});
    const trace=await (await fetch(base+'/api/chef-v2/trace?trace_id='+encodeURIComponent(turn.trace_id),{headers})).json();
    assert.equal(trace.feedback.rating,'down');assert.ok(trace.events.length);
    assert.equal((await fetch(base+'/api/chef-v2/feedback-export')).status,401);
    const exported=await (await fetch(base+'/api/chef-v2/feedback-export',{headers})).json();
    assert.equal(exported.episodes[0].trace.id,turn.trace_id);
    assert.equal(exported.episodes[0].feedback.comment,'合成回饋：需要更具體的步驟');
    if(process.env.YUJIA_SMOKE_BROWSER==='true'){
      const {runBrowser}=require('./feedback-browser-smoke.cjs');
      await runBrowser(base,password);
    }
    console.log('PASS: authenticated gateway -> production Next.js -> Python; draft/save, feedback, trace detail, private export; legacy routes blocked.');
  }finally{
    await new Promise(r=>gateway.close(r));
    await writeFile(stopFile,'stop');
    if(child.exitCode===null)await new Promise(resolve=>{const timer=setTimeout(()=>{child.kill();resolve();},20000);child.once('exit',()=>{clearTimeout(timer);resolve();});});
    await rm(directory,{recursive:true,force:true});
  }
}
main().catch(error=>{console.error(error.message);process.exitCode=1;});
