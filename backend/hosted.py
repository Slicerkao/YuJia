"""Run the private-beta gateway and existing application as one host unit."""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    # Render assigns the public URL at runtime, avoiding a manual circular setup.
    if not os.getenv('PUBLIC_ORIGIN') and os.getenv('RENDER_EXTERNAL_URL'):
        os.environ['PUBLIC_ORIGIN'] = os.environ['RENDER_EXTERNAL_URL']
    for key in ('DEMO_USERNAME', 'DEMO_PASSWORD', 'PUBLIC_ORIGIN', 'OPENAI_API_KEY', 'OPENAI_MODEL', 'YUJIA_V2_DATA_DIR'):
        if not os.getenv(key):
            raise SystemExit(f'Missing required server configuration: {key}')
    children = []
    failed = False
    def stop(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    try:
        children.append(subprocess.Popen([sys.executable, '-m', 'backend.launch', '--production', '--mode', 'openai', '--demo'], cwd=root))
        children.append(subprocess.Popen(['node', 'scripts/hosted-gateway.cjs'], cwd=root))
        while all(p.poll() is None for p in children):
            time.sleep(.5)
        failed = True
    except KeyboardInterrupt:
        pass
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=15)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
    if failed:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
