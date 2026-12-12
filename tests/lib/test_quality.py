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
        unchanged = self.validator.validate_final('Same text', 'Same\ntext')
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

    def test_explicit_numeric_scales_compare_by_value(self):
        cases = (
            ('Meta settles for up to $17bn.', 'Meta和解金额高达170亿美元。'),
            ('Waymo provides 500,000 rides.', 'Waymo提供50万次乘车。'),
            ('Exports reached 6.3m tonnes.', '出口量达到630万吨。'),
            ('The fee was $15,000.', '费用为1.5万美元。'),
        )

        for source, translation in cases:
            with self.subTest(source=source):
                report = self.validator.validate_final(source, translation)

                self.assertNotIn(
                    'number_mismatch',
                    [item.code for item in report.warnings])

    def test_scaled_number_magnitude_change_remains_a_warning(self):
        cases = (
            ('The settlement was $17bn.', '和解金额为17亿美元。'),
            ('There were 500,000 rides.', '共有5万次乘车。'),
        )

        for source, translation in cases:
            with self.subTest(source=source):
                report = self.validator.validate_final(source, translation)

                self.assertIn(
                    'number_mismatch',
                    [item.code for item in report.warnings])

    def test_contextual_numeric_representations_compare_by_value(self):
        cases = (
            ('$65-$79bn was returned.', '返还了650亿至790亿美元。'),
            ('The rate fell by 30-50%.', '该比率下降了30%至50%。'),
            ('It has done so since the 1970s.', '自20世纪70年代以来一直如此。'),
            ('Nearly one of every 12 beers is alcohol-free.',
             '每12杯啤酒中近1杯不含酒精。'),
            ('It took eight hours but produced three useful hours.',
             '工作8小时只产生3小时有效数据。'),
            ('The delay cost half a million dollars.', '延误造成50万美元损失。'),
            ('They unloaded a 40,000-pound haul.', '他们卸下了四万磅渔获。'),
            ('The dead are no more 80 than they are 18.',
             '逝者既非八十，也非十八。'),
            ('She sang “9 to 5”.', '她演唱《朝九晚五》。'),
            ('It includes a gigawatt-hour beside 762 megawatts.',
             '它包括1吉瓦时和762兆瓦。'),
            ('The rate averaged 77 to the dollar.', '平均汇率为77比1。'),
            ('It grew in 2025 after tariffs began that year.',
             '关税于2025年生效后，2025年实现增长。'),
            ('The rebound after covid-19 was excluded.', '不包括新冠疫情后的反弹。'),
            ('The shirts were sold at 70% off.', '这些衬衫以三折出售。'),
            ('String theory has more than 10500 possible universes, '
             'collectively called the landscape.',
             '弦理论有超过10的500次方个可能宇宙，统称为景观。'),
            ('$17bnOne thing followed.', '170亿美元\n随后还有一件事。'),
            ('That was two decades ago.', '那是20年前。'),
            ('Twenty-five states objected.', '25个州表示反对。'),
            ('The page has over 2m followers.', '该页面有200多万粉丝。'),
            ('The labour force has shrunk by more than 1m.',
             '劳动力减少了100万。'),
            ('The number unemployed, just below 7m, barely changed.',
             '失业人数略低于700万，几乎没有变化。'),
            ('In the nine months to April, prices rose by 50%.',
             '在截至4月的九个月里，价格上涨了50%。'),
            ('They lived from 7000BC to 1000BC.',
             '他们生活在公元前7000年至公元前1000年。'),
            ('The pipe has a 2m radius.', '管道半径为2米。'),
            ('The trench is 2-3m deep.', '沟槽深2至3米。'),
            ('The farmer installed a 2m fence.', '农民安装了2米的围栏。'),
            ('The pipe is 2m in diameter.', '管道直径为2米。'),
            ('There are 2025 people.', '共有二〇二五人。'),
            ('The limit is 80.', '限制并非八十人。'),
            ('The estimate is 1000000000000 people.', '估计为一万亿人。'),
            ('It needs 100m training hours.', '它需要1亿个训练小时。'),
            ('People visit each day—nearly 1m a year.',
             '每天都有人到访——每年接近100万人。'),
            ('It deported 1m people and another 2.2m have left.',
             '它驱逐了100万人，另有220万人离开。'),
            ('Net immigration exceeded 2m a year.',
             '净移民人数每年超过200万。'),
            ('There will be 2.3m fewer 18-year-olds.',
             '18岁人口将减少230万。'),
            ('The video drew 1.1m views.', '该视频获得110万次观看。'),
            ('String theory has many answers. Those answers, of which early '
             'estimates counted more than '
             '10500, are known collectively as the landscape.',
             '弦理论有许多答案。这些答案据早期估计超过10的500次方，统称为景观。'),
        )

        for source, translation in cases:
            with self.subTest(source=source):
                report = self.validator.validate_final(source, translation)
                self.assertNotIn(
                    'number_mismatch',
                    [item.code for item in report.warnings])

    def test_contextual_numeric_changes_remain_warnings(self):
        cases = (
            ('$65-$79bn was returned.', '返还了650亿至780亿美元。'),
            ('It has done so since the 1970s.', '自20世纪80年代以来一直如此。'),
            ('Nearly one of every 12 beers is alcohol-free.',
             '每12杯啤酒中近2杯不含酒精。'),
            ('The delay cost half a million dollars.', '延误造成5万美元损失。'),
            ('They unloaded a 40,000-pound haul.', '他们卸下了五万磅渔获。'),
            ('The rate averaged 77 to the dollar.', '平均汇率为77比2。'),
            ('It grew in 2025 after tariffs began that year.',
             '关税于2025年生效后，2026年实现增长。'),
            ('The rebound after covid-19 was excluded.', '新冠疫情后影响了20人。'),
            ('The shirts were sold at 70% off.', '这些衬衫以四折出售。'),
            ('There were 10,500 ordinary answers.', '共有10的500次方个普通答案。'),
            ('$17bnOne thing followed.', '17亿美元\n随后还有一件事。'),
            ('The rate fell by 30-50%.', '该比率下降了30%至40%。'),
            ('The page has over 2m followers.', '该页面有200多万零1名粉丝。'),
            ('The labour force has shrunk by more than 1m.',
             '劳动力减少了100万零1人。'),
            ('They lived from 7000BC to 1000BC.',
             '他们生活在公元前700亿年至公元前1000年。'),
            ('The pipe has a 2m radius.', '管道半径为200万米。'),
            ('The trench is 2-3m deep.', '沟槽深200万至3米。'),
            ('The farmer installed a 2m fence.',
             '农民安装了200万米的围栏。'),
            ('The pipe is 2m in diameter.', '管道直径为200万米。'),
            ('There are 5 people.', '共有二〇二五人。'),
            ('The limits are 80 and 80.', '限制并非八十人。'),
            ('The estimate is 100010000 people.', '估计为一万亿人。'),
            ('String theory has more than 10500 possible universes, '
             'collectively called the landscape.',
             '弦理论有超过1的0500次方个可能宇宙，统称为景观。'),
            ('String theory has more than 10500 possible universes, '
             'collectively called the landscape.',
             '弦理论有超过105的00次方个可能宇宙，统称为景观。'),
            ("String theory's landscape survey included 10500 respondents.",
             '弦理论景观调查包括10的500次方名受访者。'),
            ('The population is protected by a 2m wall.',
             '人口受到200万米高墙的保护。'),
            ('Sales rose before workers installed a 2m cable.',
             '销量上升后，工人安装了200万米电缆。'),
            ('Researchers studying the string theory landscape collected '
             '10500 answers to their survey.',
             '研究弦理论景观的人员收集了10的500次方份调查答案。'),
            ('The estimate is 100010000 people.', '估计为一万零一亿人。'),
        )

        for source, translation in cases:
            with self.subTest(source=source):
                report = self.validator.validate_final(source, translation)
                self.assertIn(
                    'number_mismatch',
                    [item.code for item in report.warnings])

    def test_metric_m_is_not_interpreted_as_million(self):
        correct = self.validator.validate_final(
            'The tower is 2m tall.', '塔高2米。')
        parenthesized = self.validator.validate_final(
            'Each wall is 30-feet (9m) in height.',
            '每堵墙高30英尺（9米）。')
        terminal = self.validator.validate_final(
            'The cable is 2m.', '电缆长200万米。')
        square_metres = self.validator.validate_final(
            'The room is 2m².', '房间面积是200万平方米。')
        ascii_square_metres = self.validator.validate_final(
            'The room is 2m2.', '房间面积是200万平方米。')
        wrapped = self.validator.validate_final(
            'Cable length (2m).', '电缆长度（200万米）。')
        spaced_currency = self.validator.validate_final(
            'The budget is $ 2m.', '预算为200万美元。')
        wrong = self.validator.validate_final(
            'The tower is 2m tall.', '塔高200万米。')

        self.assertNotIn(
            'number_mismatch', [item.code for item in correct.warnings])
        self.assertNotIn(
            'number_mismatch', [item.code for item in parenthesized.warnings])
        for report in (terminal, square_metres, ascii_square_metres, wrapped):
            self.assertIn(
                'number_mismatch', [item.code for item in report.warnings])
        self.assertNotIn(
            'number_mismatch', [item.code for item in spaced_currency.warnings])
        self.assertIn(
            'number_mismatch', [item.code for item in wrong.warnings])

    def test_english_month_dates_are_equivalent_to_numeric_cjk_dates(self):
        equivalent = self.validator.validate_final(
            'Aug 27th 2026', '2026年8月27日')
        standalone_month = self.validator.validate_final(
            'The election in November', '11月的选举')
        period_boundary = self.validator.validate_final(
            'By the end of September, 75% is due.',
            '截至9月底，75%到期。')
        changed_day = self.validator.validate_final(
            'Aug 27th 2026', '2026年8月28日')

        self.assertNotIn(
            'number_mismatch', [item.code for item in equivalent.warnings])
        self.assertNotIn(
            'number_mismatch', [item.code for item in standalone_month.warnings])
        self.assertNotIn(
            'number_mismatch', [item.code for item in period_boundary.warnings])
        self.assertIn(
            'number_mismatch', [item.code for item in changed_day.warnings])

    def test_ambiguous_month_words_do_not_mask_added_numbers(self):
        imperative = self.validator.validate_final(
            'March 5 miles today.', '今天在3月行进5英里。')
        proper_name = self.validator.validate_final(
            'August has 2 dogs.', '8月有2只狗。')
        biography = self.validator.validate_final(
            'A biography of August has 2 chapters.', '8月的传记有2章。')
        gift = self.validator.validate_final(
            'A gift from August cost 2 dollars.', '来自8月的礼物花了2美元。')
        report_by = self.validator.validate_final(
            'A report by May cites 7 studies.', '5月的报告引用了7项研究。')

        for report in (imperative, proper_name, biography, gift, report_by):
            self.assertIn(
                'number_mismatch', [item.code for item in report.warnings])

    def test_modal_may_does_not_mask_an_added_cjk_month(self):
        lowercase = self.validator.validate_final(
            'This may be a policy.', '这可能是5月的政策。')
        sentence_initial = self.validator.validate_final(
            'May I call 5 people?', '5月我可以给5人打电话吗？')
        uppercase = self.validator.validate_final(
            'MAY I call 5 people?', '5月我可以给5人打电话吗？')
        date = self.validator.validate_final(
            'May 19th 2026', '2026年5月19日')

        for report in (lowercase, sentence_initial, uppercase):
            with self.subTest(source=report.translation):
                self.assertIn(
                    'number_mismatch', [item.code for item in report.warnings])
        self.assertNotIn(
            'number_mismatch', [item.code for item in date.warnings])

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

    def test_url_followed_by_cjk_prose_remains_a_warning_without_link_boundaries(self):
        prose_suffix = self.validator.validate_final(
            'This article was downloaded from https://example.test/article',
            '本文从https://example.test/article下载')
        changed_path = self.validator.validate_final(
            'This article was downloaded from https://example.test/article',
            '本文从https://example.test/other下载')

        self.assertIn(
            'url_mismatch', [item.code for item in prose_suffix.warnings])
        self.assertIn(
            'url_mismatch', [item.code for item in changed_path.warnings])

    def test_zlibrary_download_boilerplate_treats_download_as_prose(self):
        source = (
            'This article was downloaded by zlibrary from '
            'https://www.economist.com/business/article')
        equivalent = self.validator.validate_final(
            source,
            '本文由zlibrary从https://www.economist.com/business/article下载')
        changed_path = self.validator.validate_final(
            source,
            '本文由zlibrary从https://www.economist.com/business/other下载')
        extra_url = self.validator.validate_final(
            source,
            '另见https://example.test/other；本文由zlibrary从'
            'https://www.economist.com/business/article下载')

        self.assertNotIn(
            'url_mismatch', [item.code for item in equivalent.warnings])
        self.assertIn(
            'url_mismatch', [item.code for item in changed_path.warnings])
        self.assertIn(
            'url_mismatch', [item.code for item in extra_url.warnings])

    def test_cjk_url_path_extension_remains_a_mismatch(self):
        report = self.validator.validate_final(
            'This article was downloaded from https://example.test/article',
            '本文从https://example.test/article中文下载')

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

    def test_cjk_dominant_unchanged_source_does_not_warn(self):
        cjk_dominant = self.validator.validate_final(
            '优质App推荐', '优质App推荐')
        english_dominant = self.validator.validate_final(
            'China 法律', 'China 法律')

        self.assertNotIn(
            'unchanged_output',
            [item.code for item in cjk_dominant.warnings])
        self.assertIn(
            'unchanged_output',
            [item.code for item in english_dominant.warnings])

    def test_report_round_trips_to_cache_record(self):
        report = self.validator.validate_final('Source text', '')

        flags, details, state = report.to_record()

        self.assertEqual(['empty_output'], flags)
        self.assertIn('empty_output', details)
        self.assertEqual('needs_review', state)

    def test_new_semantic_cases_reduce_false_number_warnings(self):
        equivalent_cases = (
            ('Deliver a peak 150kW.', '提供150千瓦的峰值功率。'),
            ('Its share fell from 43% in 2021 to 23% last year.',
             '其份额从2021年的43%降至去年的23%。'),
            ('Polonsky Center; through Dec. 13.',
             '波隆斯基中心；至12月13日。'),
            ('Performances run (Dec. 15-20.)', '演出时间（12月15日至20日。）'),
            ('Four opened between June, 2020, and November, 2021.',
             '四家在2020年6月至2021年11月间开业。'),
            ('Prices will rise from January.', '价格将从1月起上涨。'),
            ('Capacity is 5m b/d.', '产能为每日500万桶。'),
            ('It received 178m visits in October.', '10月获得1.78亿次访问。'),
            ('China welcomed 35m foreign visitors.', '中国接待了3500万外国游客。'),
            ('It has sold 150m copies.', '已售出150m册。'),
            ('Producing around 3m vehicles.', '产量约为3m辆。'),
            ('A record 9.4m firms had debts.', '有创纪录的9.4m家企业存在债务。'),
            ('It took thirty-eight per cent of spending.', '占支出的38%。'),
            ('It secured a hundred and seventy-six convictions and almost '
             'twenty-three million dollars.',
             '它获得了176项定罪，并追回了近2300万美元。'),
            ('About seven hundred thousand people joined.', '约70万人加入。'),
            ('In the 1540s Henry VIII replaced silver.',
             '16世纪40年代，亨利八世替换了银。'),
            ('In the 1300s Queen Isabella punished him.',
             '14世纪，伊莎贝拉王后惩罚了他。'),
        )
        for source, translation in equivalent_cases:
            with self.subTest(source=source):
                report = self.validator.validate_final(source, translation)
                self.assertNotIn(
                    'number_mismatch',
                    [item.code for item in report.warnings])

        mismatch_cases = (
            ('Deliver a peak 150kW.', '提供1500千瓦的峰值功率。'),
            ('It took thirty-eight per cent of spending.', '占支出的39%。'),
            ('It secured a hundred and seventy-six convictions.',
             '它获得了177项定罪。'),
            ('Polonsky Center; through Dec. 13.', '波隆斯基中心；至12月14日。'),
        )
        for source, translation in mismatch_cases:
            with self.subTest(mismatch_source=source):
                report = self.validator.validate_final(source, translation)
                self.assertIn(
                    'number_mismatch',
                    [item.code for item in report.warnings])
