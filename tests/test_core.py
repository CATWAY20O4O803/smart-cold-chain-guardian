"""決策核心單元測試：python -m unittest discover -s tests -v"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from coldchain_core import classify, run_rule_agent, verify_and_guard


def make_tools(calls):
    return {
        "query_sop_manual": lambda symptom: calls.append(("query", symptom)) or "SOP",
        "control_edge_device": lambda action, oled_note: calls.append(
            ("control", action, oled_note)) or "ok",
        "send_emergency_ticket": lambda device_id, current_temp, reason: calls.append(
            ("ticket", device_id, current_temp)) or "ok",
    }


class TestClassify(unittest.TestCase):
    def test_boundaries(self):
        self.assertEqual(classify(4.0), "NORMAL")    # 邊界值含正常
        self.assertEqual(classify(4.1), "WARNING")
        self.assertEqual(classify(8.0), "WARNING")   # 邊界值含輕度異常
        self.assertEqual(classify(8.1), "CRITICAL")
        self.assertEqual(classify(12.5), "CRITICAL")
        self.assertEqual(classify(3.5), "NORMAL")


class TestRuleAgent(unittest.TestCase):
    def run_case(self, temp):
        calls = []
        summary = run_rule_agent(
            {"device_id": "Container-A01", "temperature": temp, "humidity": 65},
            make_tools(calls),
        )
        return calls, summary

    def test_normal(self):
        calls, _ = self.run_case(3.5)
        self.assertEqual([c[0] for c in calls], ["query", "control"])
        self.assertEqual(calls[1][1], "NORMAL")

    def test_warning(self):
        calls, _ = self.run_case(6.0)
        self.assertEqual([c[0] for c in calls], ["query", "control"])
        self.assertEqual(calls[1][1], "BOOST_COOLING")

    def test_critical(self):
        calls, _ = self.run_case(12.5)
        self.assertEqual([c[0] for c in calls], ["query", "control", "ticket"])
        self.assertEqual(calls[1][1], "BOOST_COOLING")


class TestGuardrail(unittest.TestCase):
    def test_ai_compliant_no_intervention(self):
        calls = []
        executed = [
            {"tool": "query_sop_manual"},
            {"tool": "control_edge_device", "action": "BOOST_COOLING"},
            {"tool": "send_emergency_ticket"},
        ]
        notes = verify_and_guard(
            {"device_id": "Container-A01", "temperature": 12.5},
            executed, make_tools(calls))
        self.assertEqual(notes, [])
        self.assertEqual(calls, [])

    def test_ai_forgot_everything_guard_fixes(self):
        calls = []
        notes = verify_and_guard(
            {"device_id": "Container-A01", "temperature": 12.5},
            [], make_tools(calls))
        self.assertEqual(len(notes), 2)
        self.assertEqual([c[0] for c in calls], ["control", "ticket"])
        self.assertEqual(calls[0][1], "BOOST_COOLING")

    def test_ai_wrong_action_guard_fixes(self):
        calls = []
        executed = [{"tool": "control_edge_device", "action": "NORMAL"}]
        notes = verify_and_guard(
            {"device_id": "Container-A01", "temperature": 6.0},
            executed, make_tools(calls))
        self.assertEqual(len(notes), 1)
        self.assertEqual(calls[0][1], "BOOST_COOLING")


if __name__ == "__main__":
    unittest.main()
