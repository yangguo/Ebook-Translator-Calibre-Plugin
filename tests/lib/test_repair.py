import unittest

from ...engines.base import PromptContext
from ...lib.quality import TranslationQualityValidator
from ...lib.repair import (
    RepairPolicy, StructuralRepairer, WarningRepairer,
    parse_repair_response, strip_repair_markers)


class TestRepairResponse(unittest.TestCase):
    def test_strips_markers_at_translation_boundaries(self):
        self.assertEqual(
            '译文', strip_repair_markers('[[[TRANSLATION]]]译文[[[/TRANSLATION]]]'))
        self.assertEqual(
            '译文', strip_repair_markers('[[[TRANSLATION]]]\n译文'))
        self.assertEqual(
            '译文', strip_repair_markers('[[[TRANSLATION]]\n译文'))
        self.assertEqual(
            '译文', strip_repair_markers('译文\n[[[/TRANSLATION]]'))
        self.assertEqual(
            '译文', strip_repair_markers('译文\n[[/TRANSLATION]]'))
        self.assertEqual(
            '译文', strip_repair_markers('[[TRANSLATION]]\n译文'))
        self.assertEqual(
            '{{id_00000}} 译文',
            strip_repair_markers('[[[{{id_00000}} 译文]]]'))
        self.assertEqual(
            '[保留方括号] 译文', strip_repair_markers('[保留方括号] 译文'))

    def test_parses_one_complete_sentinel_block_only(self):
        self.assertEqual(
            'repaired', parse_repair_response('[[[TRANSLATION]]]\nrepaired\n[[[/TRANSLATION]]]'))
        for invalid in (
                'repaired',
                '[[[TRANSLATION]]]a[[[/TRANSLATION]]] trailing',
                '[[[TRANSLATION]]]a[[[/TRANSLATION]]][[[TRANSLATION]]]b[[[/TRANSLATION]]]',
                '[[[TRANSLATION]]][[[TRANSLATION]]]a[[[/TRANSLATION]]]'):
            self.assertIsNone(parse_repair_response(invalid))


class TestStructuralRepairer(unittest.TestCase):
    def setUp(self):
        self.validator = TranslationQualityValidator()
        self.source = '{{id_000001}} {{id_000002}}\n\nsecond'
        self.candidate = '{{id_000001}}'
        self.report = self.validator.validate_structural(
            self.source, self.candidate, '\n\n')

    def repairer(self, attempts=2):
        return StructuralRepairer(self.validator, RepairPolicy(attempts))

    def test_skips_when_report_only_has_warnings(self):
        calls = []
        warning = self.validator.validate_final('same', 'same')
        result = self.repairer().repair(
            'same', 'same', warning, calls.append, separator='\n\n')

        self.assertEqual('same', result.translation)
        self.assertEqual([], calls)

    def test_uses_context_and_accepts_only_fully_valid_candidate(self):
        calls = []

        def translate(content, context):
            calls.append((content, context))
            return ('[[[TRANSLATION]]]\n{{id_000001}} {{id_000002}}'
                    '\n\n第二段\n[[[/TRANSLATION]]]')

        result = self.repairer().repair(
            self.source, self.candidate, self.report, translate,
            separator='\n\n')

        self.assertTrue(result.repaired)
        self.assertEqual('{{id_000001}} {{id_000002}}\n\n第二段', result.translation)
        self.assertIsInstance(calls[0][1], PromptContext)
        self.assertIn('placeholder_mismatch', calls[0][1].system_suffix)
        self.assertIn(self.source, calls[0][0])
        self.assertEqual([], result.report.blocking)

    def test_accepts_valid_unwrapped_repair_response(self):
        result = self.repairer().repair(
            self.source, self.candidate, self.report,
            lambda content, context: '{{id_000001}} {{id_000002}}\n\n第二段',
            separator='\n\n')

        self.assertTrue(result.repaired)
        self.assertEqual(
            '{{id_000001}} {{id_000002}}\n\n第二段', result.translation)
        self.assertEqual([], result.report.blocking)

    def test_strips_orphaned_repair_marker_from_unwrapped_response(self):
        result = self.repairer().repair(
            self.source, self.candidate, self.report,
            lambda content, context: (
                '[[[TRANSLATION]]]\n{{id_000001}} {{id_000002}}\n\n第二段'),
            separator='\n\n')

        self.assertTrue(result.repaired)
        self.assertEqual(
            '{{id_000001}} {{id_000002}}\n\n第二段', result.translation)

    def test_rejects_partial_repair_and_preserves_original(self):
        result = self.repairer().repair(
            self.source, self.candidate, self.report,
            lambda content, context: '[[[TRANSLATION]]]\n{{id_000001}}\n[[[/TRANSLATION]]]',
            separator='\n\n')

        self.assertFalse(result.repaired)
        self.assertEqual(self.candidate, result.translation)
        self.assertEqual(['placeholder_mismatch', 'segment_mismatch'],
                         result.details['repair_attempts'][0]['findings'])

    def test_attempt_count_is_bounded_and_stops_on_cancellation(self):
        calls = []
        result = self.repairer(20).repair(
            self.source, self.candidate, self.report,
            lambda content, context: calls.append(content) or 'invalid',
            separator='\n\n', cancelled=lambda: len(calls) == 1)

        self.assertEqual(1, len(calls))
        self.assertEqual(self.candidate, result.translation)
        self.assertEqual(2, self.repairer(20).policy.attempts)


class TestWarningRepairer(unittest.TestCase):
    def setUp(self):
        self.validator = TranslationQualityValidator()
        self.source = 'See https://example.test/x for 25 yuan.'
        self.candidate = '参见 https://other.test/x 与 30 元。'
        self.report = self.validator.validate_final(self.source, self.candidate)

    def repairer(self, attempts=2):
        return WarningRepairer(self.validator, RepairPolicy(attempts))

    def test_skips_when_report_has_no_objective_warnings(self):
        calls = []
        report = self.validator.validate_final('相同 文本', '相同\n文本')
        result = self.repairer().repair(
            '相同 文本', '相同\n文本', report,
            lambda content, context: calls.append(content),
            prompt_source='相同 文本')

        self.assertFalse(result.repaired)
        self.assertEqual([], calls)

    def test_sends_prompt_with_source_candidate_and_instruction(self):
        calls = []

        def translate(content, context):
            calls.append((content, context))
            return ('[[[TRANSLATION]]]\n参见 https://example.test/x 与 25 元。'
                    '\n[[[/TRANSLATION]]]')

        result = self.repairer().repair(
            self.source, self.candidate, self.report, translate,
            prompt_source='wrapped {{id_000001}}')

        self.assertTrue(result.repaired)
        self.assertIsInstance(calls[0][1], PromptContext)
        self.assertIn('wrapped {{id_000001}}', calls[0][0])
        self.assertIn(self.candidate, calls[0][0])
        self.assertIn('url_mismatch', calls[0][1].system_suffix)
        self.assertIn('number_mismatch', calls[0][1].system_suffix)

    def test_accepts_retry_that_resolves_findings_without_new_ones(self):
        fixed = '参见 https://example.test/x 与 25 元。'
        result = self.repairer().repair(
            self.source, self.candidate, self.report,
            lambda content, context:
                '[[[TRANSLATION]]]\n{}\n[[[/TRANSLATION]]]'.format(fixed),
            prompt_source=self.source)

        self.assertTrue(result.repaired)
        self.assertEqual(fixed, result.translation)
        self.assertEqual((), result.report.findings)
        self.assertTrue(result.details['repaired'])
        attempts = result.details['warning_repair_attempts']
        self.assertEqual([], attempts[-1]['findings'])

    def test_rejects_retry_that_keeps_or_adds_findings(self):
        # The retry fixes the URL but still loses the number.
        result = self.repairer().repair(
            self.source, self.candidate, self.report,
            lambda content, context:
                '参见 https://example.test/x。',
            prompt_source=self.source)

        self.assertFalse(result.repaired)
        self.assertEqual(self.candidate, result.translation)
        self.assertEqual(
            ['number_mismatch'],
            result.details['warning_repair_attempts'][0]['findings'])

    def test_rejects_blank_retry_and_preserves_original(self):
        result = self.repairer().repair(
            self.source, self.candidate, self.report,
            lambda content, context: '   ',
            prompt_source=self.source)

        self.assertFalse(result.repaired)
        self.assertEqual(self.candidate, result.translation)

    def test_prepends_system_prefix_to_repair_instruction(self):
        calls = []
        prefix = ' Translate terminology consistently: Acme -> 艾克米.'

        def translate(content, context):
            calls.append((content, context))
            return '[[[TRANSLATION]]]\n参见 https://example.test/x 与 25 元。\n[[[/TRANSLATION]]]'

        result = self.repairer().repair(
            self.source, self.candidate, self.report, translate,
            prompt_source=self.source, system_prefix=prefix)

        self.assertTrue(result.repaired)
        self.assertTrue(calls[0][1].system_suffix.startswith(prefix))
        self.assertIn('url_mismatch', calls[0][1].system_suffix)

    def test_invalid_response_is_recorded_and_bounded(self):
        calls = []
        result = self.repairer().repair(
            self.source, self.candidate, self.report,
            lambda content, context: calls.append(content) or '',
            prompt_source=self.source,
            cancelled=lambda: len(calls) == 2)

        self.assertEqual(2, len(calls))
        self.assertFalse(result.repaired)
        self.assertEqual(self.candidate, result.translation)
        self.assertEqual(2, len(result.details['warning_repair_attempts']))
        self.assertEqual(
            'invalid_response',
            result.details['warning_repair_attempts'][0]['error'])

    def test_repair_records_concise_redacted_error_detail(self):
        def fail_with_secret(_content, _context):
            raise RuntimeError(
                'Authorization: Bearer sk-secret-123\n'
                'https://example.test?key=abc123\n'
                'HTTP Error 429: Too Many Requests')

        struct_result = StructuralRepairer(
            self.validator, RepairPolicy(1)).repair(
                '{{id_000001}}', 'missing',
                self.validator.validate_structural('{{id_000001}}', 'missing'),
                fail_with_secret)
        warn_result = self.repairer(1).repair(
            self.source, self.candidate, self.report, fail_with_secret,
            prompt_source=self.source)

        for entry in (
                struct_result.details['repair_attempts'][0],
                warn_result.details['warning_repair_attempts'][0]):
            self.assertEqual('RuntimeError', entry['error'])
            self.assertIn('HTTP Error 429: Too Many Requests',
                          entry['error_detail'])
            self.assertNotIn('sk-secret-123', entry['error_detail'])
            self.assertNotIn('abc123', entry['error_detail'])
