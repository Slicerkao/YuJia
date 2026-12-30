"""Transactional product state, durable jobs, receipts, trace episodes, eval curation."""
import hashlib
import json
import sqlite3
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def now():
    return datetime.now(timezone.utc).isoformat()


def uid(prefix):
    return f"{prefix}_{uuid4().hex}"


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class Conflict(ValueError):
    pass


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, *args):
        try:
            return super().__exit__(*args)
        finally:
            self.close()


class Store:
    def __init__(self, path):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS dishes(id TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS requests(id TEXT PRIMARY KEY, fingerprint TEXT, status TEXT, result TEXT);
            CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, session_id TEXT, status TEXT, data TEXT);
            CREATE TABLE IF NOT EXISTS traces(id TEXT PRIMARY KEY, data TEXT);
            CREATE TABLE IF NOT EXISTS eval_cases(id TEXT PRIMARY KEY, data TEXT);
            CREATE TABLE IF NOT EXISTS eval_runs(id TEXT PRIMARY KEY, data TEXT);
            CREATE TABLE IF NOT EXISTS vectors(id TEXT PRIMARY KEY, hash TEXT, model TEXT, vector TEXT);
            CREATE TABLE IF NOT EXISTS trace_feedback(trace_id TEXT PRIMARY KEY, data TEXT NOT NULL);
            """)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=15, factory=ClosingConnection)
        db.row_factory = sqlite3.Row
        return db

    @contextmanager
    def transaction(self):
        db = self.connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def create_session(self, db, title="新的料理討論"):
        item = {"id": uid("session"), "title": title, "revision": 0, "draft": None, "messages": [],
                "references": [], "summary": "", "history": [], "saved": [], "created_at": now(), "updated_at": now()}
        self.put_session(db, item)
        return item

    def put_session(self, db, session):
        db.execute("INSERT OR REPLACE INTO sessions VALUES (?,?)", (session["id"], encode(session)))

    def get_session(self, session_id, db=None):
        if db is None:
            with self.connect() as connection:
                return self.get_session(session_id, connection)
        row = db.execute("SELECT data FROM sessions WHERE id=?", (session_id,)).fetchone()
        if not row:
            raise ValueError("找不到這段討論。")
        return json.loads(row[0])

    def state(self, compact_traces=False):
        with self.connect() as db:
            sessions = [json.loads(r[0]) for r in db.execute("SELECT data FROM sessions")]
            dishes = [json.loads(r[0]) for r in db.execute("SELECT data FROM dishes")]
            jobs = [dict(json.loads(r["data"]), status=r["status"]) for r in db.execute("SELECT * FROM jobs")]
            if compact_traces:
                fields=('at','session_id','status','latency_ms','mode','prompt_version','input','observation','error','error_info')
                projection="'id',id,"+','.join("'%s',json_extract(data,'$.%s')"%(f,f) for f in fields)
                traces=[json.loads(r[0]) for r in db.execute('SELECT json_object('+projection+') FROM traces ORDER BY rowid DESC LIMIT 100')]
            else:
                traces = [json.loads(r[0]) for r in db.execute("SELECT data FROM traces ORDER BY rowid DESC LIMIT 100")]
            evals = [json.loads(r[0]) for r in db.execute("SELECT data FROM eval_cases ORDER BY rowid DESC")]
            runs = [json.loads(r[0]) for r in db.execute("SELECT data FROM eval_runs ORDER BY rowid DESC LIMIT 20")]
            feedback = [json.loads(r[0]) for r in db.execute("SELECT data FROM trace_feedback ORDER BY rowid DESC")]
        by_trace={f['trace_id']:f for f in feedback}
        for trace in traces:
            trace['feedback']=by_trace.get(trace['id'])
        return {"sessions": sorted(sessions, key=lambda s: s["updated_at"], reverse=True),
                "dishes": sorted(dishes, key=lambda s: s["created_at"], reverse=True), "jobs": jobs,
                "traces": traces, "eval_cases": evals, "eval_runs": runs, "feedback":feedback}

    def feedback_export(self):
        with self.connect() as db:
            rows=db.execute('SELECT f.data,t.data FROM trace_feedback f JOIN traces t ON t.id=f.trace_id ORDER BY f.rowid').fetchall()
            episodes=[{'feedback':json.loads(r[0]),'trace':json.loads(r[1])} for r in rows]
        return {'schema_version':1,'exported_at':now(),'status':'observations; not reviewed eval ground truth',
            'privacy':'Private prompts and conversation content included; review before sharing.', 'episodes':episodes}

    def trace_detail(self, trace_id):
        with self.connect() as db:
            row=db.execute('SELECT data FROM traces WHERE id=?',(trace_id,)).fetchone()
            if not row:
                raise ValueError('找不到這段執行紀錄。')
            trace=json.loads(row[0])
            feedback=db.execute('SELECT data FROM trace_feedback WHERE trace_id=?',(trace_id,)).fetchone()
            trace['feedback']=json.loads(feedback[0]) if feedback else None
            return trace

    def reserve(self, request_id, payload):
        fingerprint = hashlib.sha256(encode(payload).encode()).hexdigest()
        with self.transaction() as db:
            row = db.execute("SELECT * FROM requests WHERE id=?", (request_id,)).fetchone()
            if row:
                if row["fingerprint"] != fingerprint:
                    raise Conflict("同一請求編號不能用於不同操作。")
                if row["status"] == "done":
                    return json.loads(row["result"])
                if row["status"] == "running":
                    raise Conflict("這個操作仍在處理，請稍後重新整理。")
            db.execute("INSERT OR REPLACE INTO requests VALUES (?,?,?,NULL)", (request_id, fingerprint, "running"))
        return None

    def complete(self, db, request_id, result):
        db.execute("UPDATE requests SET status='done',result=? WHERE id=?", (encode(result), request_id))

    def fail_request(self, request_id):
        with self.transaction() as db:
            db.execute("UPDATE requests SET status='failed' WHERE id=? AND status='running'", (request_id,))

    def recover(self):
        with self.transaction() as db:
            db.execute("UPDATE jobs SET status='queued' WHERE status='running'")
            db.execute("UPDATE requests SET status='failed' WHERE status='running'")
            for row in db.execute("SELECT data FROM sessions").fetchall():
                session = json.loads(row[0])
                for i, message in enumerate(session["messages"][:]):
                    if message["role"] == "chef" and (i+1 >= len(session["messages"]) or session["messages"][i+1]["role"] == "chef"):
                        session["messages"].insert(i+1, {"id":uid("message"),"role":"system","at":now(),
                            "text":"這輪草稿已保存，但回覆因服務重啟中斷。可以查看草稿，再接著聊。"})
                self.put_session(db,session)

    def finish_turn(self, original, request, plan, accepted, alternatives, decisions, trace):
        with self.transaction() as db:
            current = self.get_session(original["id"], db)
            if current["revision"] != original["revision"]:
                raise Conflict("討論已更新，正在重新理解最新內容。")
            before = deepcopy(current.get("draft"))
            if accepted:
                draft = deepcopy(before) if before else {"id": uid("draft"), "revision": 0,
                    "title": plan["title"] or "未命名的料理方向", "claims": [], "alternatives": []}
                for edit in accepted:
                    existing = next((c for c in draft["claims"] if c["id"] == edit["item_id"]), None)
                    if edit["operation"] == "remove":
                        draft["claims"] = [c for c in draft["claims"] if c["id"] != edit["item_id"]]
                        continue
                    claim = {"id": existing["id"] if existing else uid("claim"), "kind": edit["kind"],
                             "text": edit["text"], "source": edit["intent"], "evidence": edit["evidence_quote"],
                             "message_id": request["request_id"], "review": "stated" if edit["intent"] == "chef_directive" else "proposed",
                             "reason": edit["reason"]}
                    if existing:
                        draft["claims"][draft["claims"].index(existing)] = claim
                    else:
                        draft["claims"].append(claim)
                draft["revision"] += 1
                if plan["title"]:
                    draft["title"] = plan["title"]
                current["draft"] = draft
            if current["draft"] and alternatives:
                for alt in alternatives:
                    if not any(a["text"] == alt["text"] for a in current["draft"]["alternatives"]):
                        current["draft"]["alternatives"].append({**alt, "id": uid("alt"), "message_id": request["request_id"]})
                if not accepted:
                    current["draft"]["revision"] += 1
            current["revision"] += 1
            if plan["title"] and current["title"] == "新的料理討論":
                current["title"] = plan["title"]
            current["summary"] = plan["summary"]
            current["messages"].append({"id": request["request_id"], "role": "chef", "text": request["text"],
                                        "images": request["images"], "at": now()})
            current["history"].append({"id": uid("change"), "at": now(), "revision": current["revision"],
                "draft_revision": current["draft"]["revision"] if current["draft"] else None,
                "message_id": request["request_id"], "before": before, "after": deepcopy(current["draft"]),
                "decisions": decisions, "trace_id": trace["id"]})
            job = None
            if plan["recall_query"]:
                active = db.execute("SELECT * FROM jobs WHERE session_id=? AND status IN ('queued','running','awaiting')", (current["id"],)).fetchall()
                job = next((json.loads(r["data"]) for r in active if json.loads(r["data"])["query"] == plan["recall_query"]), None)
                if job is None:
                    job = {"id": uid("job"), "session_id": current["id"], "query": plan["recall_query"],
                           "turn_id": request["request_id"], "trace_id": trace["id"], "created_at": now(), "candidate": None}
                    db.execute("INSERT INTO jobs VALUES (?,?,?,?)", (job["id"], current["id"], "queued", encode(job)))
            current["updated_at"] = now()
            self.put_session(db, current)
            # Commit the receipt with the mutation. A process crash during reply
            # generation must not cause the same turn to mutate the draft twice.
            self.complete(db, request["request_id"], {"session_id":current["id"],"trace_id":trace["id"]})
            self.put_trace(db, {**trace, "status":"committed", "result":{"draft":deepcopy(current["draft"]),
                "decisions":decisions,"reply":"回覆尚未完成。"}})
        return current, job

    def finish_reply(self, session_id, request_id, text, trace):
        with self.transaction() as db:
            session = self.get_session(session_id, db)
            # Insert after its chef message even if another turn arrived during generation.
            index = next(i for i, m in enumerate(session["messages"]) if m["id"] == request_id)
            session["messages"].insert(index + 1, {"id": uid("message"), "role": "copilot", "text": text,
                "trace_id": trace["id"], "at": now(), "sources": [source for call in trace.get("model_calls",[]) for source in call.get("web_sources",[])]})
            session["updated_at"] = now()
            self.put_session(db, session)
            self.put_trace(db, trace)
            self.complete(db, request_id, {"session_id": session_id, "trace_id": trace["id"]})

    def put_trace(self, db, trace):
        db.execute("INSERT OR REPLACE INTO traces VALUES (?,?)", (trace["id"], encode(trace)))

    def claim_job(self):
        with self.transaction() as db:
            row = db.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY rowid LIMIT 1").fetchone()
            if not row:
                return None
            db.execute("UPDATE jobs SET status='running' WHERE id=?", (row["id"],))
            return json.loads(row["data"])

    def settle_job(self, job, status):
        with self.transaction() as db:
            db.execute("UPDATE jobs SET status=?,data=? WHERE id=? AND status='running'", (status, encode(job), job["id"]))

    def artifacts(self, exclude_session=None):
        state = self.state(compact_traces=True)
        result = []
        for dish in state["dishes"]:
            result.append({"kind": "dish", "id": dish["id"], "title": dish["title"], "revision": dish["draft"]["revision"],
                           "draft": dish["draft"], "summary": dish["summary"], "synthetic": dish.get("synthetic", False),
                           "cook_records": dish.get("cook_records", [])})
        for s in state["sessions"]:
            if s["id"] != exclude_session and s["draft"]:
                result.append({"kind": "draft", "id": s["draft"]["id"], "title": s["draft"]["title"],
                    "revision": s["draft"]["revision"], "draft": s["draft"], "summary": s["summary"], "synthetic": s.get("synthetic", False)})
        return result

    def action(self, action):
        # Feedback fields are not part of legacy actions. Preserve the exact
        # pre-upgrade request fingerprint for persisted idempotency receipts.
        if action['type']!='rate_trace':
            action={k:v for k,v in action.items() if k not in ('rating','comment','feedback_revision')}
        cached = self.reserve(action["request_id"], action)
        if cached:
            return cached
        try:
            if action["type"] == "run_demo_eval":
                from .evals import run_regression
                result = run_regression()
                with self.transaction() as db:
                    db.execute("INSERT INTO eval_runs VALUES (?,?)",(result["id"],encode(result)))
                    self.complete(db,action["request_id"],result)
                return result
            with self.transaction() as db:
                kind = action["type"]
                if kind == "create_session":
                    result = {"session_id": self.create_session(db, action.get("title") or "新的料理討論")["id"]}
                elif kind == "seed_demo":
                    result = self.seed(db)
                elif kind == 'rate_trace':
                    row=db.execute('SELECT data FROM traces WHERE id=?',(action.get('target_id'),)).fetchone()
                    if not row:
                        raise ValueError('找不到這段執行紀錄。')
                    if action.get('rating') not in ('up','down') or len(action.get('comment',''))>4000:
                        raise ValueError('請選擇喜歡或不喜歡，原因最多 4000 字。')
                    trace=json.loads(row[0])
                    old=db.execute('SELECT data FROM trace_feedback WHERE trace_id=?',(trace['id'],)).fetchone()
                    previous=json.loads(old[0]) if old else None
                    if action.get('feedback_revision',0)!=(previous['revision'] if previous else 0):
                        raise Conflict('這輪回饋已在別處更新，請確認最新評分後再保存。')
                    event={'rating':action['rating'],'comment':action.get('comment',''),'at':now()}
                    feedback={'id':previous['id'] if previous else uid('feedback'),'trace_id':trace['id'],
                        'session_id':trace['session_id'],'prompt_version':trace.get('prompt_version'),
                        'tester':'owner','status':'unreviewed','revision':(previous['revision'] if previous else 0)+1,
                        'created_at':previous['created_at'] if previous else now(),'updated_at':event['at'],
                        'rating':event['rating'],'comment':event['comment'],
                        'history':(previous['history'] if previous else [])+[event]}
                    db.execute('INSERT OR REPLACE INTO trace_feedback VALUES (?,?)',(trace['id'],encode(feedback)))
                    result={'feedback':feedback}
                elif kind == "curate_trace":
                    row = db.execute("SELECT data FROM traces WHERE id=?", (action["target_id"],)).fetchone()
                    if not row:
                        raise ValueError("找不到這段執行紀錄。")
                    trace = json.loads(row[0])
                    case = {"id": uid("case"), "trace_id": trace["id"], "version": 1, "status": "needs_review",
                        "initial_state": trace.get("initial_state"), "input": trace.get("input"),
                        "observed": trace.get("result"), "rubric": action.get("text") or "請人工補上成功條件。",
                        "created_at": now(), "privacy": "local_only; review and de-identify before export"}
                    feedback=db.execute('SELECT data FROM trace_feedback WHERE trace_id=?',(trace['id'],)).fetchone()
                    case['tester_feedback']=json.loads(feedback[0]) if feedback else None
                    case['prompt_version']=trace.get('prompt_version')
                    db.execute("INSERT INTO eval_cases VALUES (?,?)", (case["id"], encode(case)))
                    result = {"case_id": case["id"]}
                elif kind in ("record_cook", "set_stage"):
                    row = db.execute("SELECT data FROM dishes WHERE id=?", (action["target_id"],)).fetchone()
                    if not row:
                        raise ValueError("找不到這道料理。")
                    dish = json.loads(row[0])
                    if kind == "record_cook":
                        if not (action.get("text") or "").strip():
                            raise ValueError("留下一點實際煮過的觀察。")
                        dish.setdefault("cook_records", []).append({"id":uid("cook"), "text":action["text"], "at":now()})
                    else:
                        if action["text"] not in ("want_to_try", "confident", "signature"):
                            raise ValueError("請選擇料理成熟度。")
                        dish["stage"] = action["text"]
                    db.execute("UPDATE dishes SET data=? WHERE id=?", (encode(dish), dish["id"]))
                    result = {"ok":True}
                else:
                    session = self.get_session(action["session_id"], db)
                    if action.get("expected_revision") != session["revision"]:
                        raise Conflict("內容已更新，請重新整理後再試。")
                    if kind == "attach_dish":
                        row = db.execute("SELECT data FROM dishes WHERE id=?",(action["target_id"],)).fetchone()
                        if not row:
                            raise ValueError("找不到這道料理。")
                        dish = json.loads(row[0])
                        artifact = {"kind":"dish","id":dish["id"],"title":dish["title"],"summary":dish["summary"],
                                        "revision":dish["draft"]["revision"],"draft":deepcopy(dish["draft"]),
                                        "cook_records":deepcopy(dish.get("cook_records",[]))}
                        session["references"].append({"id":uid("ref"),"snapshot":artifact,"accepted_at":now()})
                        result = {"ok":True}
                    elif kind == "save_dish":
                        if not session["draft"] or not session["draft"]["claims"]:
                            raise ValueError("先聊出一些料理方向，再保存。")
                        # One dish per draft revision, even with a different HTTP request key.
                        previous = next((x for x in session["saved"] if x["draft_revision"] == session["draft"]["revision"]), None)
                        if previous:
                            result = {"dish_id": previous["dish_id"], "already_saved": True}
                        else:
                            dish = {"id": uid("dish"), "title": action.get("title") or session["draft"]["title"],
                                "draft": deepcopy(session["draft"]), "summary": session["summary"], "stage": "want_to_try",
                                "derived_from": deepcopy(session["references"]), "session_id": session["id"], "created_at": now()}
                            db.execute("INSERT INTO dishes VALUES (?,?)", (dish["id"], encode(dish)))
                            session["saved"].append({"dish_id": dish["id"], "draft_revision": session["draft"]["revision"]})
                            result = {"dish_id": dish["id"]}
                    elif kind in ("accept_reference", "dismiss_reference", "retry_job"):
                        row = db.execute("SELECT * FROM jobs WHERE id=? AND session_id=?", (action["target_id"], session["id"])).fetchone()
                        if not row:
                            raise ValueError("找不到這次搜尋。")
                        job = json.loads(row["data"])
                        if kind == "accept_reference":
                            if row["status"] != "awaiting" or not job.get("candidate"):
                                raise Conflict("這個搜尋結果已處理或尚未完成。")
                            ref = {"id": uid("ref"), "snapshot": deepcopy(job["candidate"]), "accepted_at": now()}
                            session["references"].append(ref)
                            status = "accepted"
                            session["messages"].append({"id": uid("message"), "role": "system", "text": f"已把「{job['candidate']['title']}」放進這段討論作為參考，原作不變。", "at": now()})
                        elif kind == "retry_job":
                            if row["status"] not in ("failed", "no_match"):
                                raise Conflict("目前不需要重試。")
                            status = "queued"
                        else:
                            if row["status"] not in ("queued", "running", "awaiting", "no_match", "failed"):
                                raise Conflict("搜尋已經處理。")
                            status = "dismissed"
                        db.execute("UPDATE jobs SET status=? WHERE id=?", (status, job["id"]))
                        result = {"job_id": job["id"], "status": status}
                    elif kind == "remove_reference":
                        session["references"] = [r for r in session["references"] if r["id"] != action["target_id"]]
                        result = {"ok": True}
                    elif kind in ("edit_claim", "review_claim"):
                        draft = session["draft"]
                        claim = next((c for c in (draft or {}).get("claims", []) if c["id"] == action["target_id"]), None)
                        if not claim:
                            raise ValueError("找不到這條草稿。")
                        before = deepcopy(draft)
                        if kind == "edit_claim":
                            if not action.get("text", "").strip():
                                raise ValueError("內容不能空白。")
                            claim["text"] = action["text"].strip()
                        claim["review"] = "reviewed"
                        claim["source"] = "chef_directive"
                        draft["revision"] += 1
                        session["history"].append({"id": uid("change"), "at": now(), "before": before,
                            "after": deepcopy(draft), "action": kind, "claim_id": claim["id"]})
                        result = {"ok": True}
                    else:
                        raise ValueError("不支援的操作。")
                    session["revision"] += 1
                    session["updated_at"] = now()
                    self.put_session(db, session)
                self.complete(db, action["request_id"], result)
                return result
        except Exception:
            self.fail_request(action["request_id"])
            raise

    def seed(self, db):
        existing = db.execute("SELECT id FROM dishes WHERE id='demo_fennel_lamb'").fetchone()
        if existing:
            return {"seeded": False}
        claims = [
            ("sensory_target", "白味噌的圓潤、茴香的清香，保留羊肉的濃郁。"),
            ("ingredient", "羊肩肉、白味噌、茴香、洋蔥；份量尚未決定。"),
            ("constraint", "先不加奶，避免收尾太厚重。"),
            ("technique", "羊肉先煎上色，小火燉至軟，最後再調整味噌。"),
            ("open_question", "試一點柑橘皮，能不能讓尾韻更清爽？還沒實際煮過。")]
        draft = {"id": "demo_lamb_draft", "revision": 1, "title": "白味噌茴香燉羊肉", "alternatives": [],
                 "claims": [{"id": f"demo_claim_{i}", "kind": k, "text": t, "source": "chef_directive",
                             "review": "stated", "evidence": "合成示範資料", "reason": "示範，非真實料理經驗"} for i, (k, t) in enumerate(claims)]}
        dish = {"id": "demo_fennel_lamb", "title": draft["title"], "draft": draft,
                "summary": "合成示範：上次討論濃郁與清爽的平衡，尚未試煮。", "stage": "want_to_try",
                "derived_from": [], "synthetic": True, "created_at": now()}
        db.execute("INSERT INTO dishes VALUES (?,?)", (dish["id"], encode(dish)))
        return {"seeded": True}
