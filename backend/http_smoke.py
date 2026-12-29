"""Exercise real Next proxy + Python API in one isolated smoke-test process.

Starts no external model calls; uses a temporary DB, own subprocesses and ports.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import Request,urlopen
from uuid import uuid4
from .server import ROOT


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        return sock.getsockname()[1]


def main():
    frontend_port,backend_port=port(),port()
    node=shutil.which("node")
    with tempfile.TemporaryDirectory() as directory:
        env=os.environ.copy();env["YUJIA_V2_DATA_DIR"]=directory;env["YUJIA_V2_PORT"]=str(backend_port)
        children=[]
        flags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0
        log_path=ROOT/"outputs"/"v2-http-smoke.log"
        log_path.parent.mkdir(exist_ok=True)
        with log_path.open("w",encoding="utf-8") as log:
            try:
                children.append(subprocess.Popen([sys.executable,"-m","backend.server","--mode","mock","--demo","--port",str(backend_port)],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=flags))
                children.append(subprocess.Popen([node,str(ROOT/"node_modules/next/dist/bin/next"),"start","-H","127.0.0.1","-p",str(frontend_port)],cwd=ROOT,env=env,stdout=log,stderr=log,creationflags=flags))
                base=f"http://127.0.0.1:{frontend_port}"
                def get():
                    with urlopen(base+"/api/chef-v2/state",timeout=5) as r:return json.load(r)
                ready=False
                for _ in range(60):
                    try:
                        get();ready=True;break
                    except Exception:
                        if any(p.poll() is not None for p in children):break
                        time.sleep(.5)
                if not ready:
                    raise RuntimeError("Services not reachable; see outputs/v2-http-smoke.log")
                def post(op,payload):
                    with urlopen(Request(base+"/api/chef-v2/"+op,data=json.dumps(payload).encode(),headers={"content-type":"application/json"}),timeout=20) as r:return json.load(r)
                sid=post("action",{"type":"create_session","request_id":str(uuid4())})["session_id"]
                def session():return next(s for s in get()["sessions"] if s["id"]==sid)
                def action(kind,**extra):return post("action",{"type":kind,"session_id":sid,"expected_revision":session()["revision"],"request_id":str(uuid4()),**extra})
                def turn(text):return post("turn",{"session_id":sid,"request_id":str(uuid4()),"text":text,"images":[],"web_search":False})
                with urlopen(base+"/copilot") as response:
                    assert "料理" in response.read().decode()
                turn("想做茴香味噌羊肉，濃郁但清爽，這次不加奶。")
                did=action("save_dish")["dish_id"]
                original=next(d for d in get()["dishes"] if d["id"]==did)
                turn("也許加一點鮮奶油會比較好？先聊聊。")
                assert any("不加奶" in c["text"] for c in session()["draft"]["claims"])
                turn("我改主意了，這版可以加一點鮮奶油。")
                assert any("鮮奶油" in c["text"] for c in session()["draft"]["claims"])
                assert original==next(d for d in get()["dishes"] if d["id"]==did)
                turn("幫我找上次的味噌羊肉草稿。")
                job=None
                for _ in range(40):
                    job=next((j for j in get()["jobs"] if j["session_id"]==sid and j["status"]=="awaiting"),None)
                    if job:break
                    time.sleep(.2)
                assert job and not session()["references"]
                action("accept_reference",target_id=job["id"])
                assert session()["references"]
                action("curate_trace",target_id=get()["traces"][0]["id"],text="候選只有接受後才可使用。")
                run=action("run_demo_eval")
                assert run["passed"]==run["total"]
                result={"http_e2e":"passed","snapshot_preserved":True,"background_retrieval":"approved","regression":f"{run['passed']}/{run['total']}"}
                (ROOT/"outputs"/"v2-http-smoke.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
                print(json.dumps(result),flush=True)
                if os.getenv("V2_PLAYWRIGHT_MODULE"):
                    browser_env=env.copy();browser_env["V2_SMOKE_URL"]=base
                    subprocess.run([node,str(ROOT/"scripts/v2-browser-smoke.cjs")],cwd=ROOT,env=browser_env,check=True,timeout=100)
            finally:
                for child in reversed(children):
                    if child.poll() is None:child.terminate()
                for child in children:
                    try:child.wait(timeout=8)
                    except subprocess.TimeoutExpired:child.kill();child.wait()


if __name__=="__main__":main()
