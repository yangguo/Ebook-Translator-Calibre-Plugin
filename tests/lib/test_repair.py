import unittest

from ...engines.base import PromptContext
from ...lib.quality import TranslationQualityValidator
from ...lib.repair import (
    RepairPolicy, StructuralRepairer, parse_repair_response,
    strip_repair_markers)


class TestRepairResponse(unittest.TestCase):
    def test_strips_markers_at_translation_boundaries(self):
        self.assertEqual(
            '译文', strip_repair_markers('[[[TRANSLATION]]]译文[[[/TRANSLATION]]]'))
        self.assertEqual(
            '译文', strip_repair_markers('[[[TRANSLATION]]]\n译文'))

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
