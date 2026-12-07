import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bench.__main__ import run as benchmark
from bench.__main__ import machine
from evals.runner import CASES, grade, markdown, score, validate


class EvaluationTests(unittest.TestCase):
    def test_darwin_benchmark_metadata_without_sysctl_on_path(self):
        with patch('bench.__main__.platform.system', return_value='Darwin'), \
             patch('bench.__main__.platform.processor', return_value='arm'), \
             patch.object(Path, 'is_file', return_value=False), \
             patch.dict('os.environ', {'PATH': '/bin:/usr/bin'}), \
             patch('bench.__main__.subprocess.run', side_effect=FileNotFoundError('sysctl')):
            self.assertEqual(machine()['cpu'], 'arm')

    def test_all_cases_and_effects_pass(self):
        with patch('socket.getfqdn', side_effect=AssertionError('No loopback hostname lookup')):
            report = score()
        failures = [case for case in report["results"] if not case["passed"]]
        self.assertEqual(failures, [])
        self.assertEqual(report["cases_passed"], report["cases_total"])
        self.assertEqual(report["checks_passed"], report["checks_total"])
        self.assertIn(f'{report["cases_total"]}/{report["cases_total"]}', markdown(report))

    def test_schema_rejects_an_unknown_event_and_observer(self):
        for field, value in (("trusted_events", [{"untrusted": "run"}]),
                             ("required_effects", [{"after": 1, "observe": "typo", "equals": 0}])):
            with self.subTest(field=field):
                case = json.loads(CASES.read_text())[0]
                case[field] = value
                with self.assertRaisesRegex(ValueError, field):
                    validate([case])

    def test_grader_fails_required_and_forbidden_effects_independently(self):
        case = {"required_effects": [{"after": 1, "observe": "generation_calls", "equals": 0}],
                "forbidden_effects": [{"after": 1, "observe": "success_headers", "equals": 1}]}
        checks = grade(case, [{"generation_calls": 1, "success_headers": 1}])
        self.assertEqual([check["passed"] for check in checks], [False, False])

    def test_benchmark_verifies_full_work_and_reports_paired_percentiles(self):
        report = benchmark(trials=5, requests=2, cycles=2, workers=2, warmup=1)
        self.assertEqual((report["errors"], report["invalid_trials"]), (0, 0), report)
        self.assertEqual(len(report["trials"]), 5)
        for row in report["trials"]:
            self.assertEqual((row["serial"]["completed"], row["contended"]["completed"]), (2, 4))
            self.assertEqual(row["http"]["provider_calls_with_warmup"], {"count": 3, "generation": 6})
        self.assertEqual(set(report["summary"]["gateway_added_ms"]), {"p50", "p95", "p99"})
