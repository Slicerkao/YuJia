import json
import tempfile
import threading
import unittest
from copy import deepcopy
from pathlib import Path
from http.server import ThreadingHTTPServer
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from .store import Store, Conflict
from .engine import Engine, validate
from .model import Model
from .schema import Action
from .server import make_handler


class ChefV2Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name)/"test.sqlite3")
        self.engine = Engine(self.store)
        self.counter = 0
        self.sid = self.action("create_session")["session_id"]

    def tearDown(self):
        self.temp.cleanup()

    def action(self, kind, **kwargs):
        self.counter += 1
        payload = {"type":kind,"request_id":f"action-test-{self.counter:04}",**kwargs}
        if kind not in ("create_session","seed_demo","curate_trace","run_demo_eval"):
            payload.setdefault("session_id",self.sid)
            payload.setdefault("expected_revision",self.store.get_session(payload["session_id"])["revision"])
        return self.store.action(Action.model_validate(payload).model_dump())

    def turn(self,text,sid=None,request_id=None):
        self.counter += 1
        request = {"session_id":sid or self.sid,"request_id":request_id or f"turn-test-{self.counter:04}","text":text,"images":[],"web_search":False}
        self.engine.turn(request)
        return self.store.get_session(request["session_id"])

    def form(self):
        return self.turn("想做茴香味噌羊肉，清爽但濃郁，這次不加奶。")

    def test_observation_does_not_force_draft(self):
        self.assertIsNone(self.turn("今天市場看到茴香，先留個念頭。")["draft"])

    def test_form_correct_save_continue_preserves_snapshot(self):
        first = self.form()
        saved = self.action("save_dish")["dish_id"]
        original = deepcopy(next(d for d in self.store.state()["dishes"] if d["id"]==saved))
        latest = self.turn("我改主意了，這版可以加一點鮮奶油。")
        self.assertTrue(any("鮮奶油" in c["text"] for c in latest["draft"]["claims"]))
        self.assertEqual(original,next(d for d in self.store.state()["dishes"] if d["id"]==saved))
        self.assertGreater(latest["draft"]["revision"],first["draft"]["revision"])
        second = self.action("save_dish")["dish_id"]
        self.assertNotEqual(second,saved)
        self.assertEqual(latest["draft"]["id"],self.store.get_session(self.sid)["draft"]["id"])

    def test_tentative_does_not_overwrite_decision(self):
        first = self.form()
        old = next(c for c in first["draft"]["claims"] if c["kind"]=="constraint")
        result = self.turn("也許加一點鮮奶油會比較好？先聊聊。")
        self.assertEqual(old,next(c for c in result["draft"]["claims"] if c["id"]==old["id"]))
        self.assertTrue(result["draft"]["alternatives"])

    def test_save_retries_and_same_revision_do_not_duplicate(self):
        self.form()
        first = self.action("save_dish")
        second = self.action("save_dish")
        self.assertEqual(first["dish_id"],second["dish_id"])
        self.assertEqual(len(self.store.state()["dishes"]),1)

    def test_turn_idempotency_and_request_collision(self):
        first = self.turn("想做羊肉，這次不加奶。",request_id="stable-turn-key")
        second = self.turn("想做羊肉，這次不加奶。",request_id="stable-turn-key")
        self.assertEqual(first,second)
        with self.assertRaises(Conflict):
            self.turn("不同內容",request_id="stable-turn-key")

    def test_retrieval_requires_acceptance_and_preserves_source(self):
        self.action("seed_demo")
        original = deepcopy(self.store.state()["dishes"][0])
        self.turn("幫我找上次的味噌羊肉草稿。")
        job = self.store.claim_job()
        candidates,_ = self.engine.search(job["query"],self.store.artifacts(self.sid))
        candidate, recap = Model().rank(job["query"],candidates)
        job.update(candidate=candidate,recap=recap)
        self.store.settle_job(job,"awaiting")
        self.assertEqual(self.store.get_session(self.sid)["references"],[])
        self.action("accept_reference",target_id=job["id"])
        result = self.turn("接著這個方向整理，這次想做清爽一點。")
        self.assertTrue(result["draft"]["claims"])
        self.assertEqual(original,self.store.state()["dishes"][0])
        new_id=self.action("save_dish")["dish_id"]
        new=next(d for d in self.store.state()["dishes"] if d["id"]==new_id)
        self.assertEqual(new["derived_from"][0]["snapshot"]["id"],original["id"])

    def test_dismissed_running_job_cannot_return_as_pending(self):
        self.turn("幫我找上次的羊肉草稿。")
        job=self.store.claim_job()
        self.action("dismiss_reference",target_id=job["id"])
        job["recap"]="late result"
        self.store.settle_job(job,"awaiting")
        self.assertEqual(self.store.state()["jobs"][0]["status"],"dismissed")

    def test_no_match_for_unrelated_query(self):
        self.action("seed_demo")
        self.assertEqual(self.engine.local_search("找以前的巧克力蛋糕",self.store.artifacts()),[])

    def test_manual_edit_revision_and_stale_action(self):
        session=self.form()
        claim=session["draft"]["claims"][0]
        self.action("edit_claim",target_id=claim["id"],text="Chef 自己調整的味道")
        with self.assertRaises(Conflict):
            self.action("save_dish",expected_revision=session["revision"])

    def test_restart_keeps_saved_data_and_recovers_jobs(self):
        self.form();self.action("save_dish")
        self.turn("幫我找上次的羊肉草稿。")
        self.store.claim_job()
        restarted=Store(self.store.path);restarted.recover()
        self.assertEqual(len(restarted.state()["dishes"]),1)
        self.assertEqual(restarted.state()["jobs"][0]["status"],"queued")

    def test_trace_curation_is_pending_review(self):
        self.form()
        trace=self.store.state()["traces"][0]
        self.action("curate_trace",target_id=trace["id"],text="只有明確授權才能更動。")
        case=self.store.state()["eval_cases"][0]
        self.assertEqual(case["status"],"needs_review")
        self.assertTrue(case["initial_state"])

    def test_rejected_ai_revision_is_visible_in_trace(self):
        self.form()
        self.turn("也許加奶？先聊聊。")
        trace=self.store.state()["traces"][0]
        self.assertTrue(any(d["action"]=="alternative" for d in trace["result"]["decisions"]))

    def test_observation_reports_real_alternative_without_claiming_rewrite(self):
        self.form()
        before=self.store.get_session(self.sid)['draft']
        self.turn('也許加奶？先聊聊。')
        after=self.store.get_session(self.sid)['draft']
        observation=self.store.state()['traces'][0]['observation']
        self.assertEqual(observation['draft_before'],before['revision'])
        self.assertEqual(observation['draft_after'],after['revision'])
        self.assertEqual(observation['revised'],0)
        self.assertEqual(observation['added'],0)
        self.assertEqual(observation['alternatives_added'],1)

    def test_observation_does_not_invent_edits_for_discussion_only(self):
        self.form()
        self.turn('聊聊慢燉的技法。')
        observation=self.store.state()['traces'][0]['observation']
        self.assertEqual(observation['draft_before'],observation['draft_after'])
        self.assertEqual(observation['added']+observation['revised']+observation['removed'],0)
        self.assertFalse(observation['retrieval_queued'])

    def test_browse_dish_attach_and_explicit_cook_record(self):
        self.action("seed_demo")
        self.action("attach_dish",target_id="demo_fennel_lamb")
        self.assertEqual(len(self.store.get_session(self.sid)["references"]),1)
        self.action("record_cook",target_id="demo_fennel_lamb",text="實際煮了：尾韻還可以更清爽。")
        self.assertEqual(len(self.store.state()["dishes"][0]["cook_records"]),1)

    def test_mock_eval_produces_separate_result(self):
        result=self.action("run_demo_eval")
        self.assertEqual(result["passed"],result["total"])
        self.assertGreaterEqual(result["total"],6)
        self.assertEqual(len(self.store.state()["sessions"]),1)

    def test_loopback_api_auth_and_invalid_input(self):
        server=ThreadingHTTPServer(("127.0.0.1",0),make_handler(self.store,self.engine,"test-token"))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        url=f"http://127.0.0.1:{server.server_port}"
        try:
            with self.assertRaises(HTTPError) as error:
                urlopen(url+"/state")
            self.assertEqual(error.exception.code,401)
            headers={"Authorization":"Bearer test-token","Content-Type":"application/json"}
            with urlopen(Request(url+"/state",headers=headers)) as response:
                self.assertEqual(json.load(response)["runtime"]["mode"],"mock")
            with self.assertRaises(HTTPError) as error:
                urlopen(Request(url+"/turn",headers=headers,data=b'{}'))
            self.assertEqual(error.exception.code,400)
        finally:
            server.shutdown();server.server_close()

    def test_stale_proposal_replans_against_latest_revision(self):
        first=self.form()
        item=next(c for c in first["draft"]["claims"] if c["kind"]=="sensory_target")
        outer=self
        class RacingModel(Model):
            def __init__(self):
                super().__init__();self.revisions=[]
            def plan(self,context,images,web):
                self.revisions.append(context["revision"])
                if len(self.revisions)==1:
                    outer.action("edit_claim",target_id=item["id"],text="Chef 手動調整的感官目標")
                return super().plan(context,images,web)
        model=RacingModel()
        self.engine=Engine(self.store,model_factory=lambda:model)
        final=self.turn("我改主意了，這版可以加一點鮮奶油。")
        self.assertEqual(len(model.revisions),2)
        self.assertGreater(model.revisions[1],model.revisions[0])
        self.assertEqual(next(c for c in final["draft"]["claims"] if c["id"]==item["id"])["text"],"Chef 手動調整的感官目標")
        self.assertEqual(sum(m["text"]=="我改主意了，這版可以加一點鮮奶油。" for m in final["messages"]),1)

    def test_reply_failure_does_not_repeat_committed_mutation(self):
        class BrokenReply(Model):
            def respond(self,*args):
                raise TimeoutError()
        self.engine=Engine(self.store,model_factory=BrokenReply)
        final=self.turn("想做羊肉，這次不加奶。",request_id="reply-failure-key")
        again=self.turn("想做羊肉，這次不加奶。",request_id="reply-failure-key")
        self.assertEqual(final,again)
        self.assertIn("回覆生成暫時中斷",final["messages"][-1]["text"])


if __name__ == "__main__":
    unittest.main()
