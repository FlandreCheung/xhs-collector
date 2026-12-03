import json
import os
import socket
import subprocess
import sys
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class ServiceTest(unittest.TestCase):
    def setUp(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.base = f"http://127.0.0.1:{self.port}"
        folder = self.enterContext(TemporaryDirectory(prefix="xhs-api-test-"))
        self.db = Path(folder) / "app.db"

    def request(self, path, body=None, method=None):
        request = Request(
            self.base + path, data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json"}, method=method,
        )
        try:
            return urlopen(request, timeout=10)
        except HTTPError as error:
            return error

    def json_request(self, path, body=None, method=None):
        with self.request(path, body, method) as response:
            return response.status, json.load(response)

    @contextmanager
    def server(self):
        process = subprocess.Popen([
            sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1",
            "--port", str(self.port), "--log-level", "warning", "--timeout-graceful-shutdown", "2",
        ], env={**os.environ, "XHS_DB_PATH": str(self.db)})
        try:
            for _ in range(80):
                if process.poll() is not None:
                    self.fail("FastAPI exited before startup")
                try:
                    if self.json_request("/api/health")[0] == 200:
                        break
                except (URLError, ConnectionResetError):
                    pass
                time.sleep(0.05)
            else:
                self.fail("FastAPI did not start")
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=8)

    def create(self, keyword="露营", **extra):
        return self.json_request("/api/tasks", {"keyword": keyword, "target_count": 7, **extra})

    def test_stream_and_persistence_after_process_restart(self):
        with self.server() as first:
            code, created = self.create(like_prob=0, filters={"sort": "latest"})
            self.assertEqual(code, 201)
            self.assertEqual(created["filters"]["sort"], "latest")
            path = f"/api/tasks/{created['id']}"
            with self.request(path + "/events") as response:
                self.assertIn("text/event-stream", response.headers["Content-Type"])
                snapshots = [json.loads(line[6:]) for line in response if line.startswith(b"data: ")]
            self.assertEqual([state["progress"] for state in snapshots if state["progress"]], [15, 35, 60, 85, 100])
            self.assertEqual(snapshots[-1]["status"], "completed")
            self.assertEqual(snapshots[-1]["success_count"], 7)
            self.assertEqual(self.json_request(path), (200, snapshots[-1]))

        with self.server() as second:
            self.assertNotEqual(first.pid, second.pid)
            self.assertEqual(self.json_request(path), (200, snapshots[-1]))
            self.assertEqual(self.json_request("/api/tasks"), (200, [snapshots[-1]]))
            self.assertTrue(self.db.is_file())

    def test_validation_and_missing_task(self):
        with self.server():
            for fields, field in [
                ({"keyword": "  "}, "keyword"), ({"target_count": 0}, "target_count"),
                ({"target_count": 101}, "target_count"), ({"target_count": 1.5}, "target_count"),
                ({"target_count": True}, "target_count"), ({"target_count": "7"}, "target_count"),
                ({"like_prob": 1.1}, "like_prob"), ({"collect_prob": -1}, "collect_prob"),
                ({"like_prob": float("nan")}, "like_prob"), ({"filters": {"scope": "unknown"}}, "filters"),
            ]:
                with self.subTest(fields=fields):
                    code, payload = self.json_request("/api/tasks", {"keyword": "有效", "target_count": 7, **fields})
                    self.assertEqual(code, 422)
                    self.assertEqual(payload["detail"][0]["loc"][1], field)
            self.assertEqual(self.json_request("/api/tasks"), (200, []))
            self.assertEqual(self.json_request("/api/tasks/999/events")[0], 404)

            path = "/api/tasks/candidate-search"
            params = {"keyword": "露营", "target_count": 6}
            code, payload = self.json_request(path, {**params, "filters": {"distance": "unknown"}})
            self.assertEqual(code, 422)
            self.assertEqual(payload["detail"][0]["loc"], ["body", "filters", "distance"])
            code, payload = self.json_request(path, {**params, "filters": {"distance": "nearby"}})
            self.assertEqual(code, 409)
            self.assertIn("请先登录", payload["detail"])

    def test_interrupted_run_and_queued_task_on_restart(self):
        with self.server() as process:
            _, active = self.create("运行中")
            _, queued = self.create("等待中")
            active_path = f"/api/tasks/{active['id']}"
            queued_path = f"/api/tasks/{queued['id']}"
            self.assertEqual(self.json_request(active_path)[1]["status"], "running")
            self.assertEqual(self.json_request(queued_path)[1]["status"], "queued")
            process.kill()
            process.wait(timeout=8)

        with self.server():
            interrupted = self.json_request(active_path)[1]
            self.assertEqual(interrupted["status"], "failed")
            self.assertIn("服务在任务运行期间停止", interrupted["logs"][-1]["message"])
            with self.request(queued_path + "/events") as response:
                last = [json.loads(line[6:]) for line in response if line.startswith(b"data: ")][-1]
            self.assertEqual(last["status"], "completed")
