"""Local-only UI. Run with python app.py; no additional dependencies."""
from __future__ import annotations

import argparse
from collections import deque
from datetime import datetime
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import webbrowser

ROOT = Path(__file__).resolve().parent


class App:
    def __init__(self, root=ROOT):
        self.root = root
        self.output = root / "result.json"
        self.lock = threading.RLock()
        self.token = secrets.token_urlsafe(32)
        self.logs = deque(maxlen=200)
        self.state = "idle"
        self.message = "准备就绪"
        self.process = None

    def read(self):
        raw = self.output.read_bytes() if self.output.exists() else b'{"results": []}'
        payload = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(payload, dict) or not isinstance(payload.get("results", []), list):
            raise ValueError("结果文件格式不正确")
        return payload, hashlib.sha256(raw).hexdigest()

    def snapshot(self):
        with self.lock:
            data, revision = self.read()
            return {"data": data, "revision": revision, "token": self.token,
                    "job": {"state": self.state, "message": self.message, "logs": list(self.logs)}}

    def feedback(self, body):
        with self.lock:
            if self.state == "running":
                raise ValueError("采集进行中，请完成后再保存反馈")
            data, revision = self.read()
            if body.get("revision") != revision:
                raise ValueError("结果已更新，请刷新后再保存反馈")
            index = body.get("index")
            if type(index) is not int or not 0 <= index < len(data.get("results", [])):
                raise ValueError("找不到这条创意")
            rating = body.get("rating", "")
            if rating != "" and (type(rating) is not int or not 1 <= rating <= 5):
                raise ValueError("评分应为1到5，或留空")
            accepted = body.get("accepted", "")
            note = body.get("note", "")
            if accepted not in ("", "认可", "不认可") or not isinstance(note, str) or len(note) > 5000:
                raise ValueError("反馈格式不正确或备注过长")
            data["results"][index]["用户反馈"] = {"评分": rating, "是否认可": accepted, "备注": note.strip()}
            self.write_result(data)
            return self.snapshot()

    def write_result(self, data):
        temp = self.root / ".result-saving.json"
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.output)

    def start(self, body):
        values = []
        for name, default, maximum in (("limit", 8, 50), ("pages", 10, 30), ("pool", 300, 1000)):
            value = body.get(name, default)
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError(f"{name}应在1到{maximum}之间")
            values.append(value)
        with self.lock:
            if self.state == "running" or self.process is not None:
                raise ValueError("已有任务正在运行")
            self.state, self.message = "running", "正在准备采集…"
            self.logs.clear()
            threading.Thread(target=self.worker, args=tuple(values), daemon=True).start()

    def worker(self, limit, pages, pool):
        pending = self.root / ".pending-result.json"
        network_error = ""
        try:
            # Import current feedback through the existing CLI before replacing results.
            if self.output.exists():
                pending.write_bytes(self.output.read_bytes())
            else:
                pending.unlink(missing_ok=True)
            before = pending.read_bytes() if pending.exists() else None
            env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
            process = subprocess.Popen(
                [sys.executable, str(self.root / "run.py"), "--output", str(pending),
                 "--analysis-limit", str(limit), "--candidate-pages", str(pages), "--skim-limit", str(pool)],
                cwd=self.root, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace",
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            with self.lock:
                self.process = process
            for line in process.stdout:
                line = re.sub(r"sk-[\w-]+", "[密钥已隐藏]", line.strip())
                if line:
                    if line.startswith("[网络错误] "):
                        network_error = line[len("[网络错误] "):]
                    with self.lock:
                        self.logs.append(line)
                        if line.startswith("["):
                            self.message = line
            code = process.wait()
            with self.lock:
                raw = pending.read_bytes() if pending.exists() else None
                if code != 0 or raw is None or raw == before:
                    raise RuntimeError(network_error or "本次采集未完成，原有结果已保留。请展开运行日志查看原因。")
                data = json.loads(raw)
                if not data.get("results"):
                    for failure in data.get("失败诊断", [])[:5]:
                        self.logs.append(re.sub(r"sk-[\w-]+", "[密钥已隐藏]", str(failure.get("详情", ""))))
                    raise RuntimeError("本次没有成功分析的创意，原有结果已保留。请查看运行日志。")
                if self.output.exists():
                    history = self.root / "history"
                    history.mkdir(exist_ok=True)
                    backup = history / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json")
                    backup.write_bytes(self.output.read_bytes())
                self.write_result(data)
                self.state = "done"
                self.message = f"采集完成，获得 {len(data['results'])} 条创意"
        except Exception as exc:
            with self.lock:
                self.state = "error"
                self.message = re.sub(r"sk-[\w-]+", "[密钥已隐藏]", str(exc))
        finally:
            with self.lock:
                pending.unlink(missing_ok=True)
                self.process = None


def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send(self, status, body, content_type="application/json; charset=utf-8"):
            raw = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(raw)

        def local_request(self):
            port = self.server.server_port
            return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

        def do_GET(self):
            if not self.local_request():
                return self.send(403, {"error": "仅允许本地访问"})
            path = self.path.split("?", 1)[0]
            try:
                if path == "/api/state":
                    return self.send(200, app.snapshot())
                assets = {"/": ("index.html", "text/html; charset=utf-8"),
                          "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                          "/style.css": ("style.css", "text/css; charset=utf-8")}
                if path in assets:
                    name, kind = assets[path]
                    return self.send(200, (app.root / "web" / name).read_bytes(), kind)
                return self.send(404, {"error": "未找到页面"})
            except (ValueError, OSError) as exc:
                return self.send(500, {"error": str(exc)})

        def do_POST(self):
            if not self.local_request() or self.headers.get("X-App-Token") != app.token:
                return self.send(403, {"error": "请从本地页面操作"})
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 < length <= 32768:
                    raise ValueError("请求大小不正确")
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError("请求格式不正确")
                if self.path == "/api/feedback":
                    return self.send(200, app.feedback(body))
                if self.path == "/api/run":
                    app.start(body)
                    return self.send(202, {"ok": True})
                return self.send(404, {"error": "未找到接口"})
            except (ValueError, OSError) as exc:
                return self.send(400, {"error": str(exc)})

    return Handler


def main():
    parser = argparse.ArgumentParser(description="B站创意猎手 · 本地工作台")
    parser.add_argument("--port", type=int, default=7860)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    app = App()
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(app))
    except OSError:
        print(f"端口 {args.port} 已被占用。若网页已启动，请直接访问；或使用 --port 7861。")
        return 1
    url = f"http://127.0.0.1:{server.server_port}"
    print(f"创意猎手已启动：{url}\n关闭此窗口可停止网页服务。", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        with app.lock:
            if app.process and app.process.poll() is None:
                app.process.terminate()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
