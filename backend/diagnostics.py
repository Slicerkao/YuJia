"""Allowlisted diagnostics: never serialize exception messages, bodies or keys."""
import json
import os
import re

KNOWN_CODES = {'invalid_api_key', 'insufficient_quota', 'rate_limit_exceeded',
               'model_not_found', 'invalid_json_schema', 'unsupported_parameter',
               'unsupported_value', 'invalid_request_error', 'context_length_exceeded'}
KNOWN_PARAMS = {'model', 'text.format.schema', 'text.format', 'reasoning.effort',
                'max_output_tokens', 'input', 'tools'}


def error_info(error):
    status = getattr(error, 'status_code', None)
    status = status if isinstance(status, int) and 100 <= status <= 599 else None
    code = getattr(error, 'code', None)
    param = getattr(error, 'param', None)
    kind = type(error).__name__
    if status == 401:
        category, message = 'authentication', '模型 API 金鑰驗證失敗，請檢查 Render 的 OPENAI_API_KEY。'
    elif code == 'insufficient_quota':
        category, message = 'quota', '模型 API 額度不足，請檢查 OpenAI API 的付款與額度設定。'
    elif status == 429:
        category, message = 'rate_limit', '模型 API 暫時限制請求頻率，請稍後再試。'
    elif status == 404 or code == 'model_not_found':
        category, message = 'model_access', '模型不存在或此 API 帳號無權使用，請檢查 OPENAI_MODEL。'
    elif status == 400:
        category, message = 'request_format', '模型 API 拒絕請求格式；需要檢查程式的模型參數或輸出 schema。'
    elif kind in ('APITimeoutError', 'TimeoutError'):
        category, message = 'timeout', '模型回覆逾時，這輪請查看執行紀錄後再試。'
    elif kind == 'APIConnectionError':
        category, message = 'connection', '伺服器暫時無法連到模型 API，請稍後再試。'
    else:
        category, message = 'internal', '料理夥伴暫時無法完成這輪，請查看執行紀錄。'
    return {'category': category, 'message': message, 'status_code': status,
            'code': code if isinstance(code,str) and code in KNOWN_CODES else None,
            'param': param if isinstance(param,str) and param in KNOWN_PARAMS else None,
            'error_type': kind if re.fullmatch(r'[A-Za-z]{1,60}',kind) else 'Error'}


def log_failure(error, stage):
    info = error_info(error)
    print(json.dumps({'event':'model_failure', 'stage':stage, **info},ensure_ascii=True),flush=True)
    return info


def startup_probe(directory, mode):
    probe_id = os.getenv('YUJIA_STARTUP_PROBE_ID', '')
    if mode != 'openai' or not re.fullmatch(r'[a-zA-Z0-9-]{1,80}',probe_id):
        return
    marker = directory / ('probe-' + probe_id + '.done')
    try:
        marker.touch(exist_ok=False)  # At most once, even if the service restarts.
    except FileExistsError:
        return
    print(json.dumps({'event':'synthetic_model_probe','status':'started'}),flush=True)
    try:
        if os.getenv('YUJIA_STARTUP_PROBE_CASE') == 'accept-offer':
            from .acceptance_probe import run
            result=run()
            print(json.dumps({'event':'synthetic_acceptance_probe',**result},ensure_ascii=True),flush=True)
            return
        from .model import Model
        model=Model(mode)
        model.plan({'CURRENT_MESSAGE':'合成部署連線測試：請簡短問候，不建立料理草稿。',
            'summary':'', 'recentMessages':[], 'currentDraft':None, 'acceptedReferences':[],
            'image_count':0, 'revision':0}, [], False)
        captured=bool(model.calls and model.calls[0].get('request_source','').startswith('sdk_http_body'))
        print(json.dumps({'event':'synthetic_model_probe','status':'passed','prompt_capture_verified':captured}),flush=True)
    except Exception as error:
        log_failure(error, 'synthetic_startup_probe')
