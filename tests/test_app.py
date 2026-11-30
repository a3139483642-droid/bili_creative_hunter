import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from app import App
from hunter.store import Store


class AppTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = App(Path(self.temp.name))
        self.original = {"results": [{"创意名称": "测试创意", "视频BVID": "BVtest", "用户反馈": {}}]}
        self.app.write_result(self.original)

    def test_feedback_persistence_and_stale_write(self):
        revision = self.app.snapshot()["revision"]
        self.app.feedback({"revision": revision, "index": 0, "rating": 4, "accepted": "认可", "note": "值得尝试"})
        self.assertEqual(self.app.read()[0]["results"][0]["用户反馈"]["评分"], 4)
        with self.assertRaisesRegex(ValueError, "已更新"):
            self.app.feedback({"revision": revision, "index": 0})

    def test_feedback_blocked_during_run(self):
        self.app.state = "running"
        with self.assertRaisesRegex(ValueError, "采集进行中"):
            self.app.feedback({})

    def test_one_star_is_low_feedback(self):
        self.app.feedback({"revision": self.app.snapshot()["revision"], "index": 0,
                           "rating": 1, "accepted": "", "note": ""})
        store = Store(self.app.root / "test.sqlite3")
        try:
            store.import_feedback_file(self.app.output, 1)
            self.assertEqual(store.con.execute("SELECT usefulness FROM feedback").fetchone()[0], 0.2)
        finally:
            store.close()

    def test_failed_run_preserves_results(self):
        self.app.state = "running"
        proc = Mock(stdout=["failure\n"], wait=Mock(return_value=1))
        with patch("app.subprocess.Popen", return_value=proc):
            self.app.worker(8, 10, 300)
        self.assertEqual(self.app.read()[0], self.original)
        self.assertEqual(self.app.state, "error")

    def test_empty_run_preserves_results(self):
        def launch(*args, **kwargs):
            (self.app.root / ".pending-result.json").write_text('{"results": []}', encoding="utf-8")
            return Mock(stdout=[], wait=Mock(return_value=0))
        with patch("app.subprocess.Popen", side_effect=launch):
            self.app.worker(8, 10, 300)
        self.assertEqual(self.app.read()[0], self.original)
        self.assertEqual(self.app.state, "error")

    def test_network_error_is_shown_without_replacing_results(self):
        message = "B站接口 HTTPS/TLS 连接失败；当前域名解析地址：28.0.0.31。"
        proc = Mock(stdout=["[网络错误] " + message + "\n"], wait=Mock(return_value=1))
        with patch("app.subprocess.Popen", return_value=proc):
            self.app.worker(8, 10, 300)
        self.assertEqual(self.app.message, message)
        self.assertEqual(self.app.read()[0], self.original)
        self.assertFalse((self.app.root / ".pending-result.json").exists())

    def test_success_backs_up_previous_results(self):
        new = {"results": [{"创意名称": "新的灵感"}]}
        def launch(*args, **kwargs):
            (self.app.root / ".pending-result.json").write_text(json.dumps(new), encoding="utf-8")
            return Mock(stdout=["[分析成功] 1/1\n"], wait=Mock(return_value=0))
        with patch("app.subprocess.Popen", side_effect=launch):
            self.app.worker(1, 10, 300)
        self.assertEqual(self.app.read()[0], new)
        backup = next((self.app.root / "history").glob("*.json"))
        self.assertEqual(json.loads(backup.read_text(encoding="utf-8")), self.original)
        self.assertEqual(self.app.state, "done")

    def test_duplicate_run_rejected(self):
        self.app.state = "running"
        with self.assertRaisesRegex(ValueError, "已有任务"):
            self.app.start({})


if __name__ == "__main__":
    unittest.main()
