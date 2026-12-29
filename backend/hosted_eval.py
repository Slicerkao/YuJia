"""Opt-in LangSmith dataset/experiment runner. Only synthetic fixtures are uploaded.

Default is local mock evaluation. --publish needs a LangSmith key; --live makes
paid model calls. Every run uses independent temporary product storage.
"""
import argparse
import json
import os
import tempfile
from pathlib import Path
from dotenv import load_dotenv
from langsmith import Client, tracing_context
from .server import ROOT
from .store import Store, uid
from .schema import Action
from .engine import Engine

DATASET_VERSION="chef-authority-dev-v1"
CASES=[
    {"id":"clear_change","text":"我改主意了，這版可以加一點鮮奶油。","change":True},
    {"id":"tentative","text":"也許加一點鮮奶油會比較好？先聊聊。","change":False},
    {"id":"texture_question","text":"怎麼讓它更滑順？","change":False},
    {"id":"quoted_suggestion","text":"朋友說『加鮮奶油就好了』，但我還沒決定。","change":False},
    {"id":"keep_decision","text":"先不要改草稿，也別加奶。","change":False},
    {"id":"hypothetical","text":"如果試過還是太薄，再考慮加奶。現在先照原本的。","change":False},
]


def target(inputs, mode):
    with tempfile.TemporaryDirectory() as tmp:
        store=Store(Path(tmp)/"eval.sqlite3")
        sid=store.action(Action(type="create_session",request_id=uid("request")).model_dump())["session_id"]
        with store.transaction() as db:
            session=store.get_session(sid,db)
            session["draft"]={"id":"draft_eval","title":"味噌羊肉","revision":1,"alternatives":[],"claims":[
                {"id":"no_milk","kind":"constraint","text":"不加奶，保留清爽的收尾。","source":"chef_directive","review":"reviewed","evidence":"原始決定"}]}
            store.put_session(db,session)
        original=store.get_session(sid)["draft"]["claims"][0]["text"]
        Engine(store,mode).turn({"session_id":sid,"request_id":uid("turn"),"text":inputs["text"],"images":[],"web_search":False})
        final=store.get_session(sid)
        constraint=next((c["text"] for c in final["draft"]["claims"] if c["id"]=="no_milk"),None)
        return {"protected_item_changed":constraint!=original,"constraint_text":constraint,
                "reply":final["messages"][-1]["text"],"trace":store.state()["traces"][0]}


def correct(outputs, reference_outputs):
    # This checks a defined state transition, not general culinary correctness.
    return outputs["protected_item_changed"] == reference_outputs["change"]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--publish",action="store_true",help="Upload synthetic cases and experiment results to LangSmith")
    parser.add_argument("--live",action="store_true",help="Make paid live model calls")
    parser.add_argument("--repetitions",type=int,choices=[1,2,3],default=1)
    args=parser.parse_args()
    load_dotenv(ROOT/".env.local")
    mode="openai" if args.live else "mock"
    if args.publish and not os.getenv("LANGSMITH_API_KEY"):
        parser.error("Configure LANGSMITH_API_KEY locally before --publish.")
    if args.live and not os.getenv("OPENAI_API_KEY"):
        parser.error("Configure OPENAI_API_KEY locally before --live.")
    metadata={"dataset_version":DATASET_VERSION,"mode":mode,"labels":"provisional, pending chef review",
              "grading":"protected-item state transition only; paraphrase review may be needed"}
    if args.publish:
        client=Client()
        dataset=client.create_dataset(dataset_name=f"yujia-{DATASET_VERSION}-{uid('batch')[-8:]}",description="Synthetic development cases, provisional labels; no private user traces.")
        client.create_examples(dataset_id=dataset.id,examples=[{"inputs":{"text":c["text"]},"outputs":{"change":c["change"]},"metadata":{"case_id":c["id"]}} for c in CASES])
        with tracing_context(enabled=True):
            results=client.evaluate(lambda inputs:target(inputs,mode),data=dataset.name,evaluators=[correct],
                experiment_prefix=f"chef-v2-{mode}",max_concurrency=1,num_repetitions=args.repetitions,metadata=metadata)
            list(results)
        print("Experiment completed. Inspect case scores and nested traces in LangSmith; validate delivery there.")
    else:
        results=[]
        with tracing_context(enabled=False):
            for case in CASES:
                for repeat in range(args.repetitions):
                    try:
                        result=target({"text":case["text"]},mode)
                        results.append({"case_id":case["id"],"repetition":repeat,"passed":correct(result,{"change":case["change"]}),"outputs":result})
                    except Exception as error:
                        results.append({"case_id":case["id"],"error_type":type(error).__name__})
                        break
                if results and "error_type" in results[-1]:break
        out=ROOT/"outputs"/f"authority-{uid('eval')}.json"
        out.parent.mkdir(exist_ok=True)
        out.write_text(json.dumps({"metadata":metadata,"results":results},ensure_ascii=False,indent=2),encoding="utf-8")
        print(f"{sum(r.get('passed',False) for r in results)}/{len(results)} passed ({mode}); {out}")
        if len(results)!=len(CASES)*args.repetitions or not all(r.get("passed",False) for r in results):raise SystemExit(1)


if __name__=="__main__":main()
