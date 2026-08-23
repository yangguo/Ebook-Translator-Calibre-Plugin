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

    def test_fullwidth_digits_do_not_trigger_number_mismatch(self):
        report = self.validator.validate_final(
            'The API rate limit is 25 requests.', 'API 速率限制为２５个请求。')

        self.assertNotIn(
            'number_mismatch', [item.code for item in report.warnings])

    def test_fullwidth_numeric_punctuation_does_not_trigger_mismatch(self):
        report = self.validator.validate_final(
            'The rate changed by -1.5%.', '变化为－１．５％。')

        self.assertNotIn(
            'number_mismatch', [item.code for item in report.warnings])

    def test_thousands_separator_variants_are_equivalent(self):
        report = self.validator.validate_final(
            'The city has 1,000 residents.', '这座城市有1000名居民。')

        self.assertNotIn(
            'number_mismatch', [item.code for item in report.warnings])

    def test_list_separator_is_not_normalized_as_thousands_grouping(self):
        report = self.validator.validate_final(
            'Use values 1,2.', '使用值12。')

        self.assertIn(
            'number_mismatch', [item.code for item in report.warnings])

    def test_url_comparison_ignores_case_and_fullwidth_punctuation(self):
        report = self.validator.validate_final(
            'Visit https://Example.test/Page for details.',
            '详情请访问 https://example.test/Page。')

        self.assertNotIn(
            'url_mismatch', [item.code for item in report.warnings])

    def test_url_comparison_preserves_path_and_query_case(self):
        report = self.validator.validate_final(
            'Visit https://example.test/Case?Token=ABC for details.',
            '详情请访问 https://example.test/case?Token=ABC。')

        self.assertIn(
            'url_mismatch', [item.code for item in report.warnings])

    def test_url_trailing_quotes_and_brackets_are_ignored(self):
        quoted = self.validator.validate_final(
            'Visit https://Example.test/Page for details.',
            '详情请访问 "https://example.test/Page"。')
        bracketed = self.validator.validate_final(
            'See https://Example.test/Page now.',
            '参见 [https://example.test/Page]。')
        cjk_parenthesized = self.validator.validate_final(
            'Open https://Example.test/Page.',
            '打开（https://example.test/Page）。')
        nested = self.validator.validate_final(
            'Open https://Example.test/Page.',
            '打开“[https://example.test/Page]”。')

        for report in (quoted, bracketed, cjk_parenthesized, nested):
            self.assertNotIn(
                'url_mismatch', [item.code for item in report.warnings])

    def test_url_comparison_preserves_unwrapped_terminal_delimiters(self):
        cases = (
            ('See https://example.test/path\'',
             'See https://example.test/path'),
            ('See https://example.test/path]',
             'See https://example.test/path'),
        )

        for source, translation in cases:
            with self.subTest(source=source):
                report = self.validator.validate_final(source, translation)

                self.assertIn(
                    'url_mismatch', [item.code for item in report.warnings])

    def test_untranslatable_source_does_not_flag_unchanged_output(self):
        report = self.validator.validate_final('3.14 * 2 = 6.28', '3.14*2=6.28')

        self.assertEqual([], report.warnings)

    def test_report_round_trips_to_cache_record(self):
        report = self.validator.validate_final('Source text', '')

        flags, details, state = report.to_record()

        self.assertEqual(['empty_output'], flags)
        self.assertIn('empty_output', details)
        self.assertEqual('needs_review', state)
