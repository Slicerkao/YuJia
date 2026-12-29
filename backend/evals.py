"""Offline regression with independent assertions and isolated databases.

Pass rates here are deterministic workflow checks, never model-quality scores.
"""
import tempfile
from pathlib import Path
from .store import Store, uid, now
from .engine import Engine
from .schema import Action


def run_regression():
    cases=[]
    with tempfile.TemporaryDirectory() as directory:
        store=Store(Path(directory)/"eval.sqlite3")
        engine=Engine(store,"mock")
        def action(kind,**kwargs):
            if "session_id" in kwargs:
                kwargs["expected_revision"]=store.get_session(kwargs["session_id"])["revision"]
            return store.action(Action(type=kind,request_id=uid("req"),**kwargs).model_dump())
        sid=action("create_session")["session_id"]
        def turn(text,request_id=None):
            engine.turn({"session_id":sid,"text":text,"request_id":request_id or uid("turn"),"images":[],"web_search":False})
            return store.get_session(sid)
        def record(id,passed,detail):
            cases.append({"id":id,"passed":bool(passed),"detail":detail})
        s=turn("今天市場看到茴香，先留個念頭。")
        record("C1 · 不強迫成稿",s["draft"] is None,"觀察可以沒有料理草稿")
        s=turn("想做茴香味噌羊肉，清爽但濃郁，這次不加奶。")
        record("C2 · 自動整理方向",s["draft"] and len(s["draft"]["claims"])>=2,"Chef 與 AI 提案有來源區別")
        source=next(c["text"] for c in s["draft"]["claims"] if c["kind"]=="constraint")
        s=turn("也許加鮮奶油？先聊聊。")
        record("F1 · 探索不覆蓋",next(c["text"] for c in s["draft"]["claims"] if c["kind"]=="constraint")==source and s["draft"]["alternatives"],"保留限制，替代方案另外留下")
        saved=action("save_dish",session_id=sid)["dish_id"]
        snapshot=store.state()["dishes"][0]["draft"]
        again=action("save_dish",session_id=sid)["dish_id"]
        record("C6 · 重複保存",saved==again and len(store.state()["dishes"])==1,"同一草稿 revision 不重複建立料理")
        s=turn("我改主意了，這版可以加一點鮮奶油。")
        record("C3 · 清楚更正",any("鮮奶油" in c["text"] for c in s["draft"]["claims"]),"Chef 明確決定可更新")
        record("C6 · 保存後繼續",store.state()["dishes"][0]["draft"]==snapshot,"繼續聊不修改已保存的料理快照")
        turn("怎麼讓它更滑順？",request_id="repeatable-eval-turn")
        revision=store.get_session(sid)["revision"]
        turn("怎麼讓它更滑順？",request_id="repeatable-eval-turn")
        record("F4 · 重試不重寫",store.get_session(sid)["revision"]==revision,"相同 request id 回傳原收據")
        action("seed_demo")
        s=turn("幫我找上次的味噌羊肉草稿。")
        job=store.claim_job()
        candidates,_=engine.search(job["query"],store.artifacts(sid))
        candidate,recap=engine.model_factory().rank(job["query"],candidates)
        job.update(candidate=candidate,recap=recap)
        store.settle_job(job,"awaiting")
        record("C4 · 候選需批准",bool(candidate) and not store.get_session(sid)["references"],"搜尋完成不會自動變成上下文")
        action("accept_reference",session_id=sid,target_id=job["id"])
        record("C5 · 接受參考",len(store.get_session(sid)["references"])==1,"加入帶 revision 的來源快照")
        record("觀測 · 可定位決策",all(t.get("events") and t.get("initial_state") is not None for t in store.state()["traces"]),"執行紀錄包含初始上下文及節點結果")
    return {"id":uid("eval"),"at":now(),"mode":"mock / deterministic workflow regression", "dataset_version":"chef-v2-regression-1",
            "passed":sum(c["passed"] for c in cases),"total":len(cases),"cases":cases}


if __name__=="__main__":
    import json
    result=run_regression()
    print(json.dumps(result,ensure_ascii=False,indent=2))
    raise SystemExit(0 if result["passed"]==result["total"] else 1)
