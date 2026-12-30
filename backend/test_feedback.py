import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
import httpx
from openai import OpenAI, AuthenticationError
from .engine import Engine
from .model import Model
from .schema import Action, Reply
from .store import Store, Conflict


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.tmp.name)/'feedback.sqlite3')
        self.sid=self.store.action(Action(type='create_session',request_id='create-test-000').model_dump())['session_id']
        self.trace=Engine(self.store).turn({'session_id':self.sid,'request_id':'turn-test-000',
            'text':'想做羊肉，這次不加奶。','images':[],'web_search':False})['trace_id']

    def tearDown(self):
        self.tmp.cleanup()

    def rate(self,key='feedback-000',revision=0,rating='down',comment='回答重複了'):
        return self.store.action(Action(type='rate_trace',request_id=key,target_id=self.trace,
            rating=rating,comment=comment,feedback_revision=revision).model_dump())

    def test_feedback_is_durable_without_changing_agent_state_and_retry_is_idempotent(self):
        before=self.store.get_session(self.sid)
        first=self.rate();again=self.rate()
        self.assertEqual(first,again)
        self.assertEqual(self.store.get_session(self.sid),before)
        reopened=Store(self.store.path)
        feedback=reopened.trace_detail(self.trace)['feedback']
        self.assertEqual(feedback['comment'],'回答重複了')
        self.assertEqual(len(feedback['history']),1)
        self.assertEqual(feedback['prompt_version'],'chef-v2.2')
        self.assertEqual(feedback['status'],'unreviewed')

    def test_feedback_edit_history_and_conflicts(self):
        self.rate()
        self.rate('feedback-001',revision=1,rating='up',comment='改看草稿後覺得有幫助')
        with self.assertRaises(Conflict):self.rate('feedback-002',revision=1)
        feedback=self.store.trace_detail(self.trace)['feedback']
        self.assertEqual(feedback['rating'],'up')
        self.assertEqual([f['rating'] for f in feedback['history']],['down','up'])

    def test_later_trace_write_cannot_erase_rating(self):
        self.rate()
        trace=self.store.trace_detail(self.trace);trace.pop('feedback')
        with self.store.transaction() as db:self.store.put_trace(db,trace)
        self.assertEqual(self.store.trace_detail(self.trace)['feedback']['rating'],'down')

    def test_compact_list_and_export_retain_full_episode(self):
        self.rate()
        listed=self.store.state(compact_traces=True)['traces'][0]
        self.assertNotIn('events',listed)
        self.assertNotIn('model_calls',listed)
        self.assertIsInstance(listed['input'],dict)
        episode=self.store.feedback_export()['episodes'][0]
        self.assertEqual(episode['trace']['id'],self.trace)
        self.assertIn('initial_state',episode['trace'])
        self.assertIn('events',episode['trace'])
        self.assertEqual(episode['feedback']['trace_id'],episode['trace']['id'])
        self.assertEqual(self.store.state()['eval_cases'],[])

    def test_unknown_trace_rejected_and_curation_keeps_feedback_as_observation(self):
        with self.assertRaises(ValueError):
            self.store.action(Action(type='rate_trace',request_id='missing-test',target_id='missing',rating='up').model_dump())
        self.rate()
        self.store.action(Action(type='curate_trace',request_id='curation-test',target_id=self.trace,text='回答需推進任務').model_dump())
        case=self.store.state()['eval_cases'][0]
        self.assertEqual(case['status'],'needs_review')
        self.assertEqual(case['tester_feedback']['rating'],'down')

    def test_pre_feedback_bootstrap_receipt_survives_schema_upgrade(self):
        current=Action(type='seed_demo',request_id='bootstrap-demo-v2').model_dump()
        legacy={k:v for k,v in current.items() if k not in ('rating','comment','feedback_revision')}
        self.assertIsNone(self.store.reserve(legacy['request_id'],legacy))
        with self.store.transaction() as db:
            self.store.complete(db,legacy['request_id'],{'seeded':False})
        before=self.store.get_session(self.sid)
        self.assertEqual(self.store.action(current),{'seeded':False})
        self.assertEqual(self.store.get_session(self.sid),before)
        changed={**current,'title':'different actual payload'}
        with self.assertRaises(Conflict):self.store.action(changed)


class PromptCaptureTests(unittest.TestCase):
    def test_actual_sdk_body_schema_and_outputs_recorded_without_headers_or_images(self):
        sent=[]
        def handler(request):
            sent.append(json.loads(request.content))
            return httpx.Response(200,json={'id':'resp_test','object':'response','created_at':0,
                'model':'test-model','status':'completed','output':[{'id':'msg_test','type':'message',
                'role':'assistant','status':'completed','content':[{'type':'output_text','text':'{"text":"完成"}','annotations':[]}]}]})
        model=Model()
        with OpenAI(api_key='fake-header-secret',http_client=httpx.Client(transport=httpx.MockTransport(handler),
                event_hooks={'request':[model.capture_request]})) as client:
            model.client=client
            answer=model.call(Reply,'測試指令',[{'type':'input_text','text':'{"CURRENT_MESSAGE":"好"}'},
                {'type':'input_image','image_url':'data:image/png;base64,PRIVATE_IMAGE_BYTES','detail':'low'}])
        call=model.calls[0]
        self.assertEqual(answer.text,'完成')
        self.assertEqual(call['request']['instructions'],sent[0]['instructions'])
        self.assertEqual(call['request']['text'],sent[0]['text'])
        self.assertTrue(call['request']['text']['format']['strict'])
        self.assertEqual(call['parsed_output'],{'text':'完成'})
        self.assertEqual(sent[0]['input'][0]['content'][1]['image_url'],'data:image/png;base64,PRIVATE_IMAGE_BYTES')
        self.assertTrue(call['request']['input'][0]['content'][1]['image_omitted'])
        encoded=json.dumps(call)
        self.assertNotIn('fake-header-secret',encoded)
        self.assertNotIn('PRIVATE_IMAGE_BYTES',encoded)

    def test_failed_sdk_call_keeps_prompt_and_safe_error(self):
        model=Model()
        def handler(request):
            return httpx.Response(401,json={'error':{'message':'fake-secret-must-not-be-recorded','type':'invalid_request_error','code':'invalid_api_key'}})
        with OpenAI(api_key='fake-header-secret',max_retries=0,http_client=httpx.Client(transport=httpx.MockTransport(handler),event_hooks={'request':[model.capture_request]})) as client,redirect_stdout(io.StringIO()):
            model.client=client
            with self.assertRaises(AuthenticationError):model.call(Reply,'keep-this-prompt',[{'type':'input_text','text':'synthetic'}])
        self.assertEqual(model.calls[0]['request']['instructions'],'keep-this-prompt')
        self.assertEqual(model.calls[0]['error_info']['code'],'invalid_api_key')
        self.assertNotIn('fake-secret-must-not-be-recorded',json.dumps(model.calls))


if __name__=='__main__':unittest.main()
