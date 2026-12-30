// Single-owner beta perimeter. TLS terminates at the hosting provider.
const http = require('node:http');
const { timingSafeEqual } = require('node:crypto');
function createGateway({username, password, origin, upstreamPort=3012}) {
  if (!username || !password || password.length < 24) throw new Error('Set a username and a password of at least 24 characters');
  const canonical = new URL(origin);
  if (canonical.protocol !== 'https:') throw new Error('PUBLIC_ORIGIN must use HTTPS');
  const expected = Buffer.from('Basic '+Buffer.from(`${username}:${password}`).toString('base64'));
  return http.createServer(async (req,res) => {
    res.setHeader('Cache-Control','no-store');
    res.setHeader('X-Content-Type-Options','nosniff');
    res.setHeader('Referrer-Policy','same-origin');
    let pathname;
    try { pathname = new URL(req.url,'http://internal').pathname; }
    catch { res.writeHead(400);return res.end('Invalid URL'); }
    if (pathname === '/healthz' && req.method === 'GET') {
      try {
        const check = await fetch(`http://127.0.0.1:${upstreamPort}/api/chef-v2/health`,{signal:AbortSignal.timeout(3000)});
        res.writeHead(check.ok?200:503,{'Content-Type':'application/json'});
        return res.end(JSON.stringify({ok:check.ok}));
      } catch { res.writeHead(503); return res.end('Unavailable'); }
    }
    const actual = Buffer.from(req.headers.authorization || '');
    if (actual.length !== expected.length || !timingSafeEqual(actual,expected)) {
      res.writeHead(401,{'WWW-Authenticate':'Basic realm="YuJia private beta", charset="UTF-8"'});
      return res.end('Sign in to the private beta');
    }
    if (!['GET','HEAD'].includes(req.method) && req.headers.origin !== canonical.origin) {
      res.writeHead(403); return res.end('Origin rejected');
    }
    if (pathname === '/') { res.writeHead(302,{Location:'/copilot'});return res.end(); }
    if (!(pathname === '/copilot' || /^\/api\/chef-v2\/(state|action|turn|health|feedback-export|trace)$/.test(pathname) || pathname.startsWith('/_next/static/') || pathname === '/favicon.ico')) {
      res.writeHead(404); return res.end('Not found');
    }
    const headers={...req.headers,host:canonical.host,'x-forwarded-host':canonical.host,'x-forwarded-proto':'https'};
    delete headers.authorization;
    const upstream=http.request({hostname:'127.0.0.1',port:upstreamPort,path:req.url,method:req.method,headers},response=>{
      res.writeHead(response.statusCode,{...response.headers,'cache-control':'no-store'});response.pipe(res);
    });
    upstream.setTimeout(180000,()=>upstream.destroy());
    upstream.on('error',()=>{if(!res.headersSent)res.writeHead(503);res.end('Service unavailable');});
    req.on('aborted',()=>upstream.destroy());req.pipe(upstream);
  });
}
module.exports={createGateway};
if(require.main===module){
  const server=createGateway({username:process.env.DEMO_USERNAME,password:process.env.DEMO_PASSWORD,origin:process.env.PUBLIC_ORIGIN});
  server.listen(Number(process.env.PORT||10000),'0.0.0.0');
  for(const signal of ['SIGTERM','SIGINT'])process.on(signal,()=>server.close(()=>process.exit(0)));
}
