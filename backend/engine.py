import math
import os
import re
import threading
import time
from copy import deepcopy
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from langsmith import tracing_context
from .model import Model, PROMPT_VERSION
from .schema import Plan
from .store import Conflict, uid, now, encode


class State(TypedDict, total=False):
    context: dict
    plan: dict
    accepted: list
    alternatives: list
    decisions: list
    committed: dict
    job: dict | None
    reply: str
    retries: int


def summarize_changes(trace):
    """Describe committed product changes, independently of the model's prose."""
    before = (trace.get('initial_state') or {}).get('draft') or {}
    after = (trace.get('result') or {}).get('draft') or {}
    old = {c['id']:c for c in before.get('claims',[])}
    new = {c['id']:c for c in after.get('claims',[])}
    old_alternatives = {c['id'] for c in before.get('alternatives',[])}
    return {'draft_before':before.get('revision'), 'draft_after':after.get('revision'),
        'added':len(new.keys()-old.keys()), 'removed':len(old.keys()-new.keys()),
        'revised':sum(old[k] != new[k] for k in old.keys() & new.keys()),
        'alternatives_added':sum(c['id'] not in old_alternatives for c in after.get('alternatives',[])),
        'rejected':sum(d['action']=='reject' for d in trace.get('result',{}).get('decisions',[])),
        'retrieval_queued':any(bool(v.get('job')) for e in trace.get('events',[]) for v in e.get('nodes',{}).values() if isinstance(v,dict))}


def validate(plan, context, approvals):
    accepted, alternatives, decisions = [], [], []
    items = {c["id"]: c for c in (context["currentDraft"] or {}).get("claims", [])}
    touched = set()
    directives = iter(approvals)
    for edit in plan["edits"]:
        directive_allowed = next(directives, False) if edit["intent"] == "chef_directive" else False
        existing = items.get(edit["item_id"])
        action, reason = "accept", "可套用的編輯"
        if edit["operation"] not in ("add", "revise", "remove") or not edit["text"].strip():
            action, reason = "reject", "無效的編輯格式"
        elif edit["operation"] != "add" and not existing:
            action, reason = "reject", "找不到編輯目標"
        elif edit["operation"] == "add" and edit["item_id"]:
            action, reason = "reject", "新增項目不可指定舊 ID"
        elif edit["item_id"] and edit["item_id"] in touched:
            action, reason = "reject", "同輪重複修改同一項"
        elif edit["intent"] == "chef_directive" and (not edit["evidence_quote"].strip() or edit["evidence_quote"] not in context["CURRENT_MESSAGE"]):
            action, reason = "reject", "找不到本輪逐字依據"
        elif edit["intent"] == "chef_directive" and not directive_allowed:
            action, reason = "alternative", "語意審查未確認 Chef 明確授權"
        elif edit["intent"] == "reference" and not context["acceptedReferences"]:
            action, reason = "reject", "尚未接受任何參考來源"
        elif edit["intent"] == "tentative":
            action, reason = "alternative", "尚在探索，不覆蓋決定"
        elif existing and existing["review"] in ("stated", "reviewed") and edit["intent"] != "chef_directive":
            action, reason = "alternative", "保留 Chef 已定的方向"
        elif edit["operation"] == "remove" and edit["intent"] != "chef_directive":
            action, reason = "reject", "刪除需要 Chef 明確授權"
        if edit["item_id"]:
            touched.add(edit["item_id"])
        if action == "accept":
            if edit["operation"] == "add" and any(c["text"] == edit["text"] for c in items.values()):
                action, reason = "skip", "相同內容已存在"
            else:
                accepted.append(edit)
        elif action == "alternative":
            alternatives.append(edit)
        decisions.append({"action":action,"reason":reason,"edit":edit})
    return accepted, alternatives, decisions


class Engine:
    def __init__(self, store, mode="mock", model_factory=None):
        self.store, self.mode = store, mode
        self.model_factory = model_factory or (lambda: Model(mode))
        self.stop = threading.Event()
        self.locks = {}
        self.locks_guard = threading.Lock()

    def session_lock(self, session_id):
        with self.locks_guard:
            return self.locks.setdefault(session_id, threading.Lock())

    def turn(self, request):
        cached = self.store.reserve(request["request_id"], request)
        if cached:
            return cached
        started = time.perf_counter()
        trace = {"id":uid("trace"),"at":now(),"session_id":request["session_id"],"mode":self.mode,
                 "trace_schema_version":2,
                 "prompt_version":PROMPT_VERSION,"input":{k:v for k,v in request.items() if k != "images"},
                 "image_count":len(request["images"]),"events":[],"status":"running"}
        model = self.model_factory()
        snapshot = None

        def load(s):
            nonlocal snapshot
            snapshot = self.store.get_session(request["session_id"])
            trace.setdefault("initial_state", {"revision":snapshot["revision"],"draft":deepcopy(snapshot["draft"]),
                "summary":snapshot["summary"],"references":deepcopy(snapshot["references"]),
                "recent_messages":[{"role":m["role"],"text":m["text"]} for m in snapshot["messages"][-14:]]})
            return {"context":{"CURRENT_MESSAGE":request["text"],"summary":snapshot["summary"],
                "recentMessages":[{"role":m["role"],"text":m["text"]} for m in snapshot["messages"][-14:]],
                "currentDraft":snapshot["draft"],"acceptedReferences":snapshot["references"],
                "image_count":len(request["images"]),"revision":snapshot["revision"]},"retries":s.get("retries",0)}

        def plan(s):
            return {"plan":Plan.model_validate(model.plan(s["context"], request["images"], request["web_search"])).model_dump()}

        def review(s):
            directives = [e for e in s["plan"]["edits"] if e["intent"] == "chef_directive"]
            approvals = model.review(s["context"], directives)
            accepted, alternatives, decisions = validate(s["plan"], s["context"], approvals)
            return {"accepted":accepted,"alternatives":alternatives,"decisions":decisions}

        def commit(s):
            try:
                current, job = self.store.finish_turn(snapshot, request, s["plan"],s["accepted"],s["alternatives"],s["decisions"],trace)
                return {"committed":{k:current[k] for k in ("id","revision","draft")},"job":job}
            except Conflict:
                return {"committed":{},"job":None}

        def route(s):
            return "respond" if s["committed"] else "retry" if s["retries"] < 1 else "conflict"

        def retry(s):
            return {"retries":s["retries"]+1}

        def conflict(s):
            raise Conflict("討論持續更新，這輪沒有套用，請再試一次。")

        def respond(s):
            try:
                reply = model.respond(s["context"],s["plan"],s["committed"],s["job"],s["decisions"])
            except Exception as error:
                trace["reply_error"] = type(error).__name__
                reply = "這輪草稿已處理，但回覆生成暫時中斷。請查看草稿與變更紀錄，再接著聊。"
                if s["job"]:
                    reply += " 找之前草稿的工作已排入佇列。"
            if self.store.get_session(request["session_id"])["revision"] != s["committed"]["revision"]:
                reply = "你在回覆生成期間又調整了內容，最新版本以料理草稿為準。這輪已記錄，我們可以接著最新的方向聊。"
            return {"reply":reply}

        graph = StateGraph(State)
        for name, fn in [("load_context",load),("plan",plan),("review_and_validate",review),("commit",commit),
                         ("retry",retry),("conflict",conflict),("respond",respond)]:
            graph.add_node(name, fn)
        for a,b in [(START,"load_context"),("load_context","plan"),("plan","review_and_validate"),
                    ("review_and_validate","commit"),("retry","load_context"),("respond",END),("conflict",END)]:
            graph.add_edge(a,b)
        graph.add_conditional_edges("commit",route,{"respond":"respond","retry":"retry","conflict":"conflict"})
        traced = os.getenv("LANGSMITH_TRACING", "false").lower() == "true" and bool(os.getenv("LANGSMITH_API_KEY"))
        try:
            with self.session_lock(request["session_id"]), tracing_context(enabled=traced, project_name=os.getenv("LANGSMITH_PROJECT","yujia-chef-v2")):
                state = {}
                for event in graph.compile().stream({}, config={"run_name":"chef-turn","tags":["yujia-v2",self.mode],
                        "metadata":{"local_trace_id":trace["id"],"session_id":request["session_id"],"prompt_version":PROMPT_VERSION}}, stream_mode="updates"):
                    trace["events"].append({"at":now(),"nodes":event})
                    for update in event.values():
                        state.update(update)
                trace["status"] = "completed"
                trace["latency_ms"] = round((time.perf_counter()-started)*1000)
                trace["model_calls"] = model.calls
                trace["result"] = {"draft":state["committed"]["draft"],"decisions":state["decisions"],"reply":state["reply"]}
                trace["observation"] = summarize_changes(trace)
                self.store.finish_reply(request["session_id"],request["request_id"],state["reply"],trace)
                return {"session_id":request["session_id"],"trace_id":trace["id"]}
        except Exception as error:
            from .diagnostics import error_info
            trace.update(status="failed",error=type(error).__name__,error_info=error_info(error),
                model_calls=model.calls,latency_ms=round((time.perf_counter()-started)*1000))
            with self.store.transaction() as db:
                self.store.put_trace(db,trace)
            self.store.fail_request(request["request_id"])
            raise

    def work(self):
        while not self.stop.is_set():
            job = self.store.claim_job()
            if not job:
                self.stop.wait(.4)
                continue
            started = time.perf_counter()
            job_trace = {"id":uid("trace"),"at":now(),"session_id":job["session_id"],"mode":self.mode,
                "prompt_version":PROMPT_VERSION,"trace_schema_version":2,
                "parent_trace_id":job["trace_id"],"input":{"text":"回想："+job["query"]},"initial_state":{},"events":[]}
            ranker=None
            try:
                artifacts = self.store.artifacts(job["session_id"])
                candidates, method = self.search(job["query"], artifacts)
                ranker=self.model_factory()
                traced=os.getenv("LANGSMITH_TRACING","false").lower()=="true" and bool(os.getenv("LANGSMITH_API_KEY"))
                with tracing_context(enabled=traced, project_name=os.getenv("LANGSMITH_PROJECT","yujia-chef-v2")):
                    from langsmith import traceable
                    candidate, recap = traceable(name="background_recall", metadata={"origin_local_trace":job["trace_id"],"job_id":job["id"]})(ranker.rank)(job["query"],candidates[:5])
                job.update(candidate=candidate,recap=recap,method=method,finished_at=now(),
                           latency_ms=round((time.perf_counter()-started)*1000))
                self.store.settle_job(job,"awaiting" if candidate else "no_match")
                job_trace.update(status="completed",latency_ms=job["latency_ms"],model_calls=ranker.calls,
                    events=[{"at":now(),"nodes":{"retrieval":{"method":method,"candidate_ids":[c["id"] for c in candidates],"selected_id":candidate["id"] if candidate else None}}}],
                    result={"draft":None,"decisions":[],"reply":recap})
            except Exception as error:
                job.update(error=type(error).__name__,recap="找草稿時暫時中斷，你可以重試，討論不受影響。",finished_at=now())
                self.store.settle_job(job,"failed")
                from .diagnostics import error_info
                job_trace.update(status="failed",error=type(error).__name__,error_info=error_info(error),
                    model_calls=ranker.calls if ranker else [])
            with self.store.transaction() as db:
                self.store.put_trace(db,job_trace)

    def search(self, query, artifacts):
        # Local fallback is transparent. Live semantic indexing is opt-in and cached.
        if self.mode == "openai" and os.getenv("YUJIA_EMBEDDINGS", "true").lower() == "true":
            try:
                return self.semantic_search(query, artifacts), "semantic-embeddings"
            except Exception:
                candidates = self.local_search(query,artifacts)
                return candidates, "local-fallback (embedding request failed)"
        return self.local_search(query,artifacts), "local-character-index"

    @staticmethod
    def local_search(query, artifacts):
        def terms(text):
            text = re.sub(r"[\s\W_]+", "", text.lower())
            return set(text[i:i+2] for i in range(max(0,len(text)-1))) | set(re.findall(r"[a-z]{3,}",text))
        q = terms(query)
        scored = []
        for artifact in artifacts:
            content = artifact["title"] + " " + artifact["summary"] + " " + " ".join(c["text"] for c in artifact["draft"]["claims"])
            overlap = len(q & terms(content))
            title_overlap = len(q & terms(artifact["title"]))
            if title_overlap >= 1 or overlap >= 3:
                scored.append((title_overlap*3+overlap, artifact))
        return [a for _,a in sorted(scored,key=lambda x:x[0],reverse=True)[:8]]

    def semantic_search(self, query, artifacts):
        import hashlib
        import json
        model = self.model_factory()
        embedding_model = os.getenv("OPENAI_EMBEDDING_MODEL","text-embedding-3-small")
        vectors = []
        for artifact in artifacts:
            text = artifact["title"]+"\n"+artifact["summary"]+"\n"+"\n".join(c["text"] for c in artifact["draft"]["claims"])
            digest = hashlib.sha256(text.encode()).hexdigest()
            with self.store.connect() as db:
                row = db.execute("SELECT * FROM vectors WHERE id=?",(artifact["id"],)).fetchone()
            if row and row["hash"] == digest and row["model"] == embedding_model:
                vector = json.loads(row["vector"])
            else:
                vector = model.client.embeddings.create(model=embedding_model,input=text).data[0].embedding
                with self.store.transaction() as db:
                    db.execute("INSERT OR REPLACE INTO vectors VALUES (?,?,?,?)",(artifact["id"],digest,embedding_model,encode(vector)))
            vectors.append((artifact,vector))
        if not vectors:
            return []
        q = model.client.embeddings.create(model=embedding_model,input=query).data[0].embedding
        def cosine(v):
            return sum(a*b for a,b in zip(q,v))/(math.sqrt(sum(x*x for x in q))*math.sqrt(sum(x*x for x in v)) or 1)
        ranked = sorted([(cosine(v),a) for a,v in vectors],key=lambda x:x[0],reverse=True)
        return [a for score,a in ranked[:8] if score >= .25]
