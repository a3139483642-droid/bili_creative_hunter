import os
import sys
import unittest
from unittest.mock import Mock, patch

import requests

import run
from hunter.bilibili import check_public_connection, public_connection_failure_message, public_session


class BilibiliNetworkTests(unittest.TestCase):
    def test_direct_session_ignores_environment_and_system_proxy(self):
        with patch.dict(os.environ, {"HTTPS_PROXY": "http://127.0.0.1:7897"}), \
                patch("requests.sessions.get_environ_proxies", return_value={"https": "http://127.0.0.1:7897"}) as proxy_lookup:
            with public_session() as session:
                settings = session.merge_environment_settings("https://api.bilibili.com/", {}, True, None, None)
                self.assertEqual(settings["proxies"], {})
                self.assertTrue(settings["verify"])
                redirect = requests.Request("GET", "https://example.bilivideo.com/video.mp4").prepare()
                self.assertEqual(session.rebuild_proxies(redirect, {}), {})
                self.assertFalse(session.trust_env)
            proxy_lookup.assert_not_called()

    def test_probe_uses_fallback_after_transient_tls_failure(self):
        response = Mock(json=Mock(return_value={"code": 0, "data": {"list": []}}))
        with patch("requests.Session.get", side_effect=[requests.exceptions.SSLError("EOF"), response]) as get:
            diagnostic = check_public_connection()
        self.assertTrue(diagnostic["成功"])
        self.assertEqual(get.call_count, 2)
        self.assertIn("ranking/v2", get.call_args.args[0])

    def test_probe_stops_after_success(self):
        response = Mock(json=Mock(return_value={"code": 0, "data": {"list": []}}))
        with patch("requests.Session.get", return_value=response) as get:
            self.assertTrue(check_public_connection()["成功"])
        self.assertEqual(get.call_count, 1)

    def test_tls_failure_reports_direct_mode_and_dns_without_claiming_cause(self):
        address = [(2, 1, 6, "", ("28.0.0.31", 443))]
        with patch("requests.Session.get", side_effect=requests.exceptions.SSLError("EOF")), \
                patch("hunter.bilibili.socket.getaddrinfo", return_value=address):
            diagnostic = check_public_connection()
        self.assertFalse(diagnostic["成功"])
        self.assertEqual(len(diagnostic["探测"]), 2)
        message = public_connection_failure_message(diagnostic)
        self.assertIn("HTTPS/TLS", message)
        self.assertIn("绕过系统和环境变量代理", message)
        self.assertIn("28.0.0.31", message)
        self.assertIn("尚未进入 AI 分析", message)

    def test_dns_failure_is_reported(self):
        with patch("requests.Session.get", side_effect=requests.ConnectionError("DNS")), \
                patch("hunter.bilibili.socket.getaddrinfo", side_effect=OSError("no DNS")):
            diagnostic = check_public_connection()
        self.assertIn("DNS解析失败", public_connection_failure_message(diagnostic))

    def test_api_error_is_not_misreported_as_tls_failure(self):
        response = Mock(json=Mock(return_value={"code": -412, "message": "请求被拒绝"}))
        with patch("requests.Session.get", return_value=response), \
                patch("hunter.bilibili.socket.getaddrinfo", return_value=[]):
            diagnostic = check_public_connection()
        message = public_connection_failure_message(diagnostic)
        self.assertIn("code=-412", message)
        self.assertNotIn("HTTPS/TLS", message)

    def test_check_command_needs_no_config_and_writes_no_store(self):
        for success, expected_code in ((True, 0), (False, 1)):
            with self.subTest(success=success), \
                    patch.object(sys, "argv", ["run.py", "--check-network"]), \
                    patch("run.check_public_connection", return_value={"成功": success, "探测": []}), \
                    patch("run.Config.load") as load_config, patch("run.Store") as store, \
                    patch("run.discover") as discover, patch("builtins.print"):
                self.assertEqual(run.main(), expected_code)
                load_config.assert_not_called()
                store.assert_not_called()
                discover.assert_not_called()

    def test_failed_preflight_prevents_collection_and_store_writes(self):
        with patch.object(sys, "argv", ["run.py"]), patch("run.Config.load"), \
                patch("run.check_public_connection", return_value={"成功": False, "探测": []}), \
                patch("run.Store") as store, patch("run.discover") as discover, patch("builtins.print"):
            self.assertEqual(run.main(), 1)
            store.assert_not_called()
            discover.assert_not_called()


if __name__ == "__main__":
    unittest.main()
