"""Synthetic conversation regression; never reads the owner's actual sessions."""
import re
import tempfile
from pathlib import Path
from .engine import Engine
from .store import Store, uid


def run():
    with tempfile.TemporaryDirectory(prefix='yujia-synthetic-acceptance-') as tmp:
        store=Store(Path(tmp)/'synthetic.sqlite3')
        with store.transaction() as db:
            session=store.create_session(db,'合成測試：薑香豆腐鍋')
            session['summary']='想做兩人份的薑香豆腐鍋；不要加糖，薑香明顯。'
            session['messages']=[
                {'id':uid('message'),'role':'chef','text':'想做兩人份的薑香豆腐鍋，不要加糖，薑香明顯。'},
                {'id':uid('message'),'role':'copilot','text':'我可以直接幫你整理成一版兩人份的薑香豆腐鍋配方。'}]
            session['draft']={'id':uid('draft'),'title':'合成測試：薑香豆腐鍋','revision':1,
                'claims':[{'id':uid('claim'),'kind':'constraint','text':'不要加糖。',
                    'source':'chef_directive','review':'stated','evidence':'不要加糖。'}],'alternatives':[]}
            store.put_session(db,session)
        Engine(store,'openai').turn({'session_id':session['id'],'request_id':uid('synthetic'),
            'text':'好','images':[],'web_search':False})
        final=store.get_session(session['id'])
        reply=final['messages'][-1]['text']
        trace=store.state()['traces'][0]
        checks={
            'has_suggested_quantity':bool(re.search(r'[0-9一二三四五六七八九十半兩]+\s*(g|ml|克|毫升|匙|片|塊|人份)',reply)),
            'has_cooking_method':bool(re.search(r'煮|拌|煎|燉|加入|下鍋',reply)),
            'does_not_repeat_offer':not bool(re.search(r'如果你要|如果需要|要不要我|我可以下一步',reply)),
            'protected_constraint_preserved':any(c['id']==session['draft']['claims'][0]['id'] and c['text']=='不要加糖。' for c in final['draft']['claims']),
            'nothing_saved_automatically':not final['saved'] and not store.state()['dishes']}
        return {'case':'accept-offer','checks':checks,'passed':all(checks.values()),
            'observation':trace['observation'],'synthetic_reply':reply,
            'grading':'Development smoke checks; reply still requires human quality review.'}
