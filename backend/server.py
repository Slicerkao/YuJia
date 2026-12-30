"""Loopback-only JSON API. Next.js is the browser-facing same-origin proxy."""
import argparse
import json
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from dotenv import load_dotenv
from pydantic import ValidationError
from .store import Store, Conflict
from .engine import Engine
from .schema import Action, Turn, validate_images

ROOT = Path(__file__).resolve().parents[1]


def make_handler(store, engine, token):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass  # Don't log request content or tokens.

        def send(self, status, body):
            raw = json.dumps(body,ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type","application/json; charset=utf-8")
            self.send_header("Content-Length",str(len(raw)))
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            self.wfile.write(raw)

        def authorized(self):
            return secrets.compare_digest(self.headers.get("Authorization", ""), "Bearer "+token)

        def do_GET(self):
            if not self.authorized():
                return self.send(401,{"error":"Unauthorized"})
            if self.path == "/health":
                return self.send(200,{"ok":True,"mode":engine.mode})
            if self.path == '/feedback-export':
                return self.send(200,store.feedback_export())
            if self.path.startswith('/trace?'):
                from urllib.parse import urlsplit, parse_qs
                trace_id=parse_qs(urlsplit(self.path).query).get('trace_id',[''])[0]
                if not trace_id or len(trace_id)>120:
                    return self.send(400,{'error':'需要 trace ID。'})
                try:
                    return self.send(200,store.trace_detail(trace_id))
                except ValueError:
                    return self.send(404,{'error':'找不到這段執行紀錄。'})
            if self.path != "/state":
                return self.send(404,{"error":"Not found"})
            state = store.state(compact_traces=True)
            state["runtime"] = {"mode":engine.mode,"framework":"Python LangGraph","model":engine.model_factory().name,
                "tracing":os.getenv("LANGSMITH_TRACING", "false").lower()=="true" and bool(os.getenv("LANGSMITH_API_KEY")),
                "storage":"SQLite","prompt_version":"chef-v2.1"}
            self.send(200,state)

        def do_POST(self):
            if not self.authorized():
                return self.send(401,{"error":"Unauthorized"})
            try:
                length = int(self.headers.get("Content-Length","0"))
                if not 0 < length <= 23_000_000:
                    return self.send(413,{"error":"請縮小照片或訊息。"})
                self.connection.settimeout(180)
                payload = json.loads(self.rfile.read(length))
                if self.path == "/turn":
                    turn = Turn.model_validate(payload)
                    validate_images(turn.images)
                    if not turn.text.strip() and not turn.images:
                        raise ValueError("請輸入一句話或加入照片。")
                    result = engine.turn(turn.model_dump())
                elif self.path == "/action":
                    result = store.action(Action.model_validate(payload).model_dump())
                else:
                    return self.send(404,{"error":"Not found"})
                self.send(200,result)
            except Conflict as error:
                self.send(409,{"error":str(error)})
            except (ValidationError,json.JSONDecodeError):
                self.send(400,{"error":"操作格式不完整，請重新整理後再試。"})
            except ValueError as error:
                self.send(400,{"error":str(error)})
            except Exception as error:
                from .diagnostics import log_failure
                info = log_failure(error, 'http_request')
                self.send(503,{"error":info['message'], "error_info":info})
    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port",type=int,default=8012)
    parser.add_argument("--mode",choices=["mock","openai"],default=None)
    parser.add_argument("--demo",action="store_true",help="Add labelled synthetic artifacts without changing existing data")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env.local")
    mode = args.mode or os.getenv("YUJIA_V2_MODE","mock")
    if mode == "openai" and not os.getenv("OPENAI_API_KEY"):
        parser.error("Live mode needs a server-side OPENAI_API_KEY.")
    directory = Path(os.getenv("YUJIA_V2_DATA_DIR",str(ROOT / ".data" / "v2")))
    directory.mkdir(parents=True,exist_ok=True)
    token_file = directory / "backend.token"
    if not token_file.exists():
        token_file.write_text(secrets.token_urlsafe(32),encoding="utf-8")
    token = token_file.read_text(encoding="utf-8").strip()
    store = Store(directory / "chef.sqlite3")
    store.recover()
    if args.demo:
        store.action(Action(type="seed_demo",request_id="bootstrap-demo-v2").model_dump())
    engine = Engine(store,mode)
    from .diagnostics import startup_probe
    threading.Thread(target=startup_probe,args=(directory,mode),daemon=True,name='synthetic-model-probe').start()
    worker = threading.Thread(target=engine.work,daemon=True,name="retrieval-worker")
    worker.start()
    server = ThreadingHTTPServer(("127.0.0.1",args.port),make_handler(store,engine,token))
    print(f"YuJia chef v2 backend: http://127.0.0.1:{args.port} | mode={mode} | SQLite",flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        engine.stop.set()
        server.server_close()


if __name__ == "__main__":
    main()
