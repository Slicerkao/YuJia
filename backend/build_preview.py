"""Create a self-contained, read-only UI replay using synthetic real workflow outputs.

This is a visual review artifact, not a replacement for the running backend.
"""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from .store import Store, uid
from .schema import Action
from .engine import Engine
from .server import ROOT


def main():
    output=ROOT/"outputs";output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        store=Store(Path(tmp)/"preview.sqlite3");engine=Engine(store)
        def action(kind,**kwargs):
            if kwargs.get("session_id"):
                kwargs["expected_revision"]=store.get_session(kwargs["session_id"])["revision"]
            return store.action(Action(type=kind,request_id=uid("preview"),**kwargs).model_dump())
        action("seed_demo")
        sid=action("create_session")["session_id"]
        def turn(text):
            engine.turn({"session_id":sid,"request_id":uid("turn"),"text":text,"images":[],"web_search":False})
        turn("想做茴香味噌羊肉，濃郁但清爽，這次不加奶。")
        action("save_dish",session_id=sid)
        turn("也許加一點鮮奶油會比較好？先聊聊。")
        turn("幫我找上次的味噌羊肉草稿。")
        job=store.claim_job()
        candidates,method=engine.search(job["query"],store.artifacts(sid))
        candidate,recap=engine.model_factory().rank(job["query"],candidates)
        job.update(candidate=candidate,recap=recap,method=method)
        store.settle_job(job,"awaiting")
        action("accept_reference",session_id=sid,target_id=job["id"])
        action("run_demo_eval")
        action("curate_trace",target_id=store.state()["traces"][0]["id"],text="只有接受搜尋結果後，才可把它視為工作參考。")
        workspace=store.state()
        workspace["runtime"]={"mode":"mock","framework":"Python LangGraph","storage":"SQLite","tracing":False,"model":"rules","offline_preview":True}
    # Bundle the actual product component; no second implementation of the UI.
    entry=output/"preview-entry.tsx"
    entry.write_text('import React from "react"; import {createRoot} from "react-dom/client"; import ChefV2 from "../components/ChefV2"; createRoot(document.getElementById("root")!).render(<ChefV2/>);',encoding="utf-8")
    node=shutil.which("node")
    # Reuse tsx's existing esbuild dependency; this optional preview needs no new packages.
    script="""const esbuild=require(require.resolve('esbuild',{paths:[require.resolve('tsx')]}));esbuild.buildSync({entryPoints:['outputs/preview-entry.tsx'],bundle:true,outfile:'outputs/preview-bundle.js',jsx:'automatic',minify:true,loader:{'.module.css':'local-css'},define:{'process.env.NODE_ENV':'\"production\"'}});"""
    subprocess.run([node,"-e",script],cwd=ROOT,check=True)
    js=(output/"preview-bundle.js").read_text(encoding="utf-8")
    css=(output/"preview-bundle.css").read_text(encoding="utf-8")
    fixture=json.dumps(workspace,ensure_ascii=False).replace("</","<\\/")
    globals_css="*{box-sizing:border-box}body{margin:0}button,input,textarea{font:inherit}button{cursor:pointer;color:inherit}h1,h2,h3,p{margin-top:0}"
    shim=f"""const workspace={fixture};window.fetch=async(url,options={{}})=>{{if(!options.method||options.method==='GET')return new Response(JSON.stringify(workspace),{{status:200,headers:{{'content-type':'application/json'}}}});return new Response(JSON.stringify({{error:'這是唯讀的離線回放。請啟動本機服務來新增訊息或保存。'}}),{{status:409,headers:{{'content-type':'application/json'}}}});}};if(!location.search)history.replaceState(null,'','?session={sid}');"""
    html=f'<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>有家 v2 · 離線 UI 回放</title><style>{globals_css}{css}</style><div id="root"></div><script>{shim}\n{js.replace("</script", "<\\/script")}</script></html>'
    (output/"yujia-v2-preview.html").write_text(html,encoding="utf-8")
    print("Created outputs/yujia-v2-preview.html: read-only actual UI + synthetic workflow records.")


if __name__=="__main__":main()
