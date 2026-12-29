"""One command launches both services, checks readiness, and cleans up its children."""
import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen
from .server import ROOT


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--mode",choices=["mock","openai"],default="mock")
    parser.add_argument("--port",type=int,default=3012)
    parser.add_argument("--backend-port",type=int,default=8012)
    parser.add_argument("--demo",action="store_true")
    parser.add_argument("--production",action="store_true",help="Serve a previously completed pnpm build")
    parser.add_argument("--stop-file",type=Path,help="Optional sentinel for graceful smoke-test shutdown")
    args=parser.parse_args()
    node=shutil.which("node")
    if not node or not (ROOT/"node_modules/next/dist/bin/next").exists():
        parser.error("Install Node and run pnpm install --frozen-lockfile in YuJia first.")
    # Refuse to attach to or stop existing listeners. Never replace an existing kitchen.
    import socket
    for port in (args.port,args.backend_port):
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1",port))
            except OSError:
                parser.error(f"Port {port} is already occupied; choose another port.")
    env=os.environ.copy()
    env["YUJIA_V2_PORT"]=str(args.backend_port)
    processes=[]
    failed=False
    import signal
    def stop(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    flags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0
    try:
        backend=[sys.executable,"-m","backend.server","--port",str(args.backend_port),"--mode",args.mode]
        if args.demo:
            backend.append("--demo")
        processes.append(subprocess.Popen(backend,cwd=ROOT,env=env,creationflags=flags))
        frontend=[node,str(ROOT/"node_modules/next/dist/bin/next"),"start" if args.production else "dev","-H","127.0.0.1","-p",str(args.port)]
        processes.append(subprocess.Popen(frontend,cwd=ROOT,env=env,creationflags=flags))
        url=f"http://127.0.0.1:{args.port}/copilot"
        print(f"Chef copilot: {url}\nMode: {args.mode}\nKeep this terminal open. Ctrl+C stops only these two services.",flush=True)
        while all(p.poll() is None for p in processes):
            if args.stop_file and args.stop_file.exists():
                break
            time.sleep(.5)
        failed=not (args.stop_file and args.stop_file.exists())
    except KeyboardInterrupt:
        pass
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    if failed:
        raise SystemExit(1)


if __name__=="__main__":
    main()
