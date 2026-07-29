import unittest

from ...engines.base import Base
from ...lib.quality import TranslationQualityValidator


class TestTranslationQualityValidator(unittest.TestCase):
    def setUp(self):
        self.validator = TranslationQualityValidator()

    def test_empty_output_is_blocking(self):
        report = self.validator.validate_final('Source text', '   ')

        self.assertEqual(['empty_output'], [item.code for item in report.blocking])
        self.assertTrue(report.needs_review)

    def test_structural_validation_compares_placeholder_multisets(self):
        report = self.validator.validate_structural(
            '{{id_000001}} {{id_000002}}', '{{id_000001}}',
            placeholder_pattern=Base.placeholder[1])

        self.assertEqual(
            ['placeholder_mismatch'], [item.code for item in report.blocking])

    def test_structural_validation_detects_merged_segment_mismatch(self):
        report = self.validator.validate_structural(
            'first\n\nsecond', '第一段', separator='\n\n')

        self.assertEqual(
            ['segment_mismatch'], [item.code for item in report.blocking])

    def test_final_validation_detects_urls_numbers_and_unchanged_output(self):
        report = self.validator.validate_final(
            'Read https://example.test/page?x=1 for 25% of cases.',
            'Read https://other.test/page?x=1 for 30% of cases.')

        self.assertEqual(
            {'url_mismatch', 'number_mismatch'},
            {item.code for item in report.warnings})
        unchanged = self.validator.validate_final('相同 文本', '相同\n文本')
        self.assertEqual(
            ['unchanged_output'], [item.code for item in unchanged.warnings])

    def test_short_text_does_not_trigger_length_warning(self):
        report = self.validator.validate_final('A', '很长的翻译文本')

        self.assertNotIn('length_outlier', [item.code for item in report.warnings])

    def test_repeated_output_is_flagged_without_changing_text(self):
        translation = '重复的译文。' * 8

        report = self.validator.validate_final('A much longer source sentence.',
                                               translation)

        self.assertIn('repetition', [item.code for item in report.warnings])
        self.assertEqual(translation, report.translation)

    def test_report_round_trips_to_cache_record(self):
        report = self.validator.validate_final('Source text', '')

        flags, details, state = report.to_record()

        self.assertEqual(['empty_output'], flags)
        self.assertIn('empty_output', details)
        self.assertEqual('needs_review', state)
