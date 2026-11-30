import unittest

from hunter.bilibili import discovery_failure_message


class DiscoveryDiagnosticsTests(unittest.TestCase):
    def test_tls_failure_does_not_claim_empty_supply(self):
        message = discovery_failure_message({"接口请求数": 2, "接口错误": [{"错误": "SSLError"}] * 2})
        self.assertIn("HTTPS/TLS", message)
        self.assertIn("尚未进入 AI 分析", message)

    def test_partial_failure_is_distinct(self):
        message = discovery_failure_message({"接口请求数": 2, "接口错误": [{"错误": "SSLError"}]})
        self.assertIn("1/2", message)
        self.assertNotIn("全部失败", message)

    def test_genuine_empty_supply(self):
        message = discovery_failure_message({"接口请求数": 2, "接口错误": []})
        self.assertIn("接口返回正常", message)


if __name__ == "__main__":
    unittest.main()
