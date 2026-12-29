const {test}=require('node:test');
const assert=require('node:assert/strict');
const http=require('node:http');
const {createGateway}=require('./hosted-gateway.cjs');
test('private beta gates data and mutations, isolates legacy routes, and checks readiness',async()=>{
  const backend=http.createServer((req,res)=>{res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify({authorization:req.headers.authorization||null,host:req.headers.host}));});
  await new Promise(r=>backend.listen(0,'127.0.0.1',r));
  const password='test-only-password-with-32-characters';
  const gateway=createGateway({username:'chef',password,origin:'https://beta.example',upstreamPort:backend.address().port});
  await new Promise(r=>gateway.listen(0,'127.0.0.1',r));
  const base=`http://127.0.0.1:${gateway.address().port}`;
  const headers={authorization:'Basic '+Buffer.from('chef:'+password).toString('base64')};
  try{
    assert.equal((await fetch(base+'/api/chef-v2/state')).status,401);
    assert.equal((await fetch(base+'/visit',{headers})).status,404);
    assert.equal((await fetch(base+'/api/chef-v2/action',{method:'POST',headers})).status,403);
    const allowed=await fetch(base+'/api/chef-v2/action',{method:'POST',headers:{...headers,origin:'https://beta.example'},body:'{}'});
    assert.equal(allowed.status,200);
    assert.deepEqual(await allowed.json(),{authorization:null,host:'beta.example'});
    assert.equal((await fetch(base+'/healthz')).status,200);
    await new Promise(r=>backend.close(r));
    assert.equal((await fetch(base+'/healthz')).status,503);
  }finally{await new Promise(r=>gateway.close(r));backend.close();}
});
test('gateway refuses missing protection or plaintext public origin',()=>{
  assert.throws(()=>createGateway({username:'chef',password:'short',origin:'https://beta.example'}));
  assert.throws(()=>createGateway({username:'chef',password:'a'.repeat(32),origin:'http://beta.example'}));
});
