import json
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock, call

from ...lib.utils import dummy
from ...lib.translation import (
    Glossary, ProgressBar, Translation, build_translation_cache_identity,
    get_engine_class, get_translation)
from ...lib.utils import uid
from ...lib.exception import (
    TranslationCanceled, TranslationContentFiltered, TranslationFailed,
    TranslationRejected)
from ...lib.cache import Paragraph
from ...engines.base import Base
from ...engines.openai import ChatgptTranslate
from ...engines.anthropic import ClaudeTranslate
from ...engines.deepl import DeeplTranslate


module_name = 'calibre_plugins.ebook_translator.lib.translation'


class TestGlossary(unittest.TestCase):
    @patch('calibre_plugins.ebook_translator.lib.glossary.open')
    def test_load_from_file(self, mock_open):
        def mock_open_function(path, mode, encoding=None, newline=None):
            if path == '/path/to/glossary.txt':
                file = Mock()
                file.read.return_value.strip.return_value = 'a\n\n\nb\nZ\n'
                mock_open.__enter__.return_value = file
                return mock_open
            else:
                raise TypeError('any glossary error.')
        mock_open.side_effect = mock_open_function

        glossary = Glossary(Base.placeholder)
        self.assertEqual([], glossary.glossary)
        glossary.load_from_file('/path/to/glossary.txt')
        self.assertEqual([('a', 'a'), ('b', 'Z')], glossary.glossary)

        glossary = Glossary(Base.placeholder)
        self.assertEqual([], glossary.glossary)
        glossary.load_from_file('/path/to/fake.txt')
        self.assertEqual([], glossary.glossary)

    @patch('calibre_plugins.ebook_translator.lib.glossary.open')
    def test_load_from_file_longer_terms_first(self, mock_open):
        file = Mock()
        file.read.return_value.strip.return_value = \
            'Harry\n哈利\n\nHarry Potter\n哈利·波特'
        mock_open.return_value.__enter__.return_value = file

        glossary = Glossary(Base.placeholder)
        glossary.load_from_file('/path/to/glossary.txt')
        content = glossary.replace('Harry Potter and Harry')
        self.assertEqual('哈利·波特 and 哈利', glossary.restore(content))

    def test_replace(self):
        glossary = Glossary(Base.placeholder)
        glossary.glossary = [('a', 'a'), ('b', 'Z')]
        self.assertEqual(
            '{{id_000000}} {{id_000001}} c', glossary.replace('a b c'))

        glossary = Glossary(DeeplTranslate.placeholder)
        glossary.glossary = [('a', 'a'), ('b', 'Z')]
        self.assertEqual(
            '<m id=000000 /> <m id=000001 /> c', glossary.replace('a b c'))

    def test_restore(self):
        glossary = Glossary(Base.placeholder)
        glossary.glossary = [('a', 'a'), ('b', 'Z')]
        self.assertEqual(
            'a Z c', glossary.restore('{{id_000000}} {{id_000001}} c'))

        glossary = Glossary(DeeplTranslate.placeholder)
        glossary.glossary = [('a', 'a'), ('b', 'Z')]
        self.assertEqual(
            'a Z c', glossary.restore('<m id=000000 /> <m id=000001 /> c'))


class TestProgressBar(unittest.TestCase):
    def test_load(self):
        progress_bar = ProgressBar()
        progress_bar.load(100)
        self.assertEqual(100, progress_bar.total)
        self.assertEqual(0.0, progress_bar.length)
        self.assertEqual(0.01, progress_bar.step)

    def test_count(self):
        progress_bar = ProgressBar()
        progress_bar.load(100)
        for count in range(1, 101):
            with self.subTest(count=count):
                self.assertEqual(count, progress_bar.count)
        self.assertEqual(1.0, round(progress_bar.length, 8))


class TestTranslation(unittest.TestCase):
    def setUp(self):
        self.translator = Mock()
        self.glossary = Mock()
        self.paragraph = Mock()
        self.streaming = Mock()
        self.cancel_request = Mock(return_value=False)
        self.log = Mock()
        self.translation = Translation(self.translator, self.glossary)

    def test_created_translation(self):
        self.assertIs(self.translation.translator, self.translator)
        self.assertIs(self.translation.glossary, self.glossary)

        self.assertFalse(self.translation.fresh)
        self.assertFalse(self.translation.batch)
        self.assertIs(dummy, self.translation.progress)
        self.assertIs(dummy, self.translation.log)
        self.assertIs(dummy, self.translation.streaming)
        self.assertIs(dummy, self.translation.callback)
        self.assertIs(dummy, self.translation.cancel_request)

        self.assertEqual(0, self.translation.total)
        self.assertIsInstance(self.translation.progress_bar, ProgressBar)
        self.assertEqual(0, self.translation.abort_count)
        self.assertTrue(hasattr(self.translation, 'token_usage'))
        self.assertEqual(0, self.translation.token_usage['total_tokens'])
        self.assertEqual(0, self.translation.token_limit)

    def test_transient_primary_error_does_not_switch_to_fallback(self):
        fallback = Mock()
        self.translator.translate.side_effect = Exception('primary failed')
        fallback.translate.return_value = 'fallback result'
        translation = Translation(
            self.translator, self.glossary, fallback, ['cannot translate'])

        with self.assertRaisesRegex(Exception, 'primary failed'):
            translation._translate_once('text')

        fallback.translate.assert_not_called()

    def test_rate_limit_does_not_switch_to_fallback(self):
        fallback = Mock()
        self.translator.translate.side_effect = Exception(
            'HTTP Error 429: Too Many Requests')
        translation = Translation(self.translator, self.glossary, fallback)

        with self.assertRaisesRegex(Exception, '429'):
            translation._translate_once('text')

        fallback.translate.assert_not_called()

    def test_content_filter_switches_to_fallback(self):
        fallback = Mock()
        fallback.translate.return_value = 'fallback result'
        self.translator.translate.side_effect = TranslationContentFiltered()
        translation = Translation(self.translator, self.glossary, fallback)

        result, engine = translation._translate_once('text')

        self.assertEqual('fallback result', result)
        self.assertIs(fallback, engine)

    @patch('calibre_plugins.ebook_translator.engines.base.request')
    def test_non_stream_content_filter_uses_fallback_end_to_end(
            self, mock_request):
        ChatgptTranslate.set_config({'api_keys': ['a'], 'stream': False})
        primary = ChatgptTranslate()
        primary.set_source_lang('English')
        primary.set_target_lang('Chinese')
        fallback = Mock(free=True)
        fallback.translate.return_value = '备用引擎译文'
        translation = Translation(primary, self.glossary, fallback)
        mock_request.return_value = json.dumps({
            'choices': [{'finish_reason': 'content_filter',
                         'message': {'content': ''}}]})

        result, engine = translation._translate_once('Sensitive source text')

        self.assertEqual('备用引擎译文', result)
        self.assertIs(fallback, engine)
        fallback.translate.assert_called_once_with('Sensitive source text')

    def test_translate_text_uses_primary_result(self):
        fallback = Mock()
        self.translator.translate.return_value = 'primary result'
        translation = Translation(
            self.translator, self.glossary, fallback, ['cannot translate'])

        result = translation.translate_text(0, 'text')

        self.assertEqual('primary result', result)
        fallback.translate.assert_not_called()

    def test_translate_text_uses_fallback_when_primary_refuses(self):
        fallback = Mock()
        self.translator.translate.return_value = \
            'Sorry, I CANNOT TRANSLATE this content.'
        fallback.translate.return_value = 'fallback result'
        translation = Translation(
            self.translator, self.glossary, fallback, ['cannot translate'])

        result = translation.translate_text(0, 'text')

        self.assertEqual('fallback result', result)
        fallback.translate.assert_called_once_with('text')

    def test_translate_text_uses_fallback_for_provider_safety_sentinel(self):
        fallback = Mock()
        fallback.translate.return_value = 'fallback result'
        self.translator.translate.return_value = '  User Safety: safe\n'
        translation = Translation(
            self.translator, self.glossary, fallback, ['cannot translate'])

        result = translation.translate_text(0, 'text')

        self.assertEqual('fallback result', result)
        fallback.translate.assert_called_once_with('text')

        fallback.reset_mock()
        self.translator.translate.return_value = \
            'The User Safety: safe label is part of this sentence.'

        self.assertEqual(
            'The User Safety: safe label is part of this sentence.',
            translation.translate_text(0, 'text'))
        fallback.translate.assert_not_called()

    def test_translate_once_rejects_provider_safety_sentinel_without_fallback(self):
        self.translator.translate.return_value = '  User Safety: safe\n'
        translation = Translation(self.translator, self.glossary)

        with self.assertRaises(TranslationRejected):
            translation._translate_once('text')

    def test_translate_once_rejects_streamed_provider_safety_sentinel_without_fallback(self):
        self.translator.translate.return_value = (
            chunk for chunk in ('User Safety: ', 'safe'))
        translation = Translation(self.translator, self.glossary)

        streamed, _ = translation._translate_once('text')

        with self.assertRaises(TranslationRejected):
            ''.join(streamed)

    def test_translate_once_rejects_provider_safety_sentinel_from_fallback(self):
        fallback = Mock()
        self.translator.translate.return_value = \
            'Sorry, I cannot translate this content.'
        fallback.translate.return_value = 'User Safety: safe'
        translation = Translation(
            self.translator, self.glossary, fallback, ['cannot translate'])

        with self.assertRaises(TranslationFailed):
            translation._translate_once('text')

        fallback.translate.assert_called_once_with('text')

    def test_translate_text_accepts_refusal_keyword_from_fallback(self):
        fallback = Mock()
        self.translator.translate.return_value = \
            'Sorry, I cannot translate this content.'
        fallback.translate.return_value = 'Sorry，这正是因为我读过她的文字。'
        translation = Translation(
            self.translator, self.glossary, fallback, ['sorry'])

        result = translation.translate_text(0, 'text')

        self.assertEqual('Sorry，这正是因为我读过她的文字。', result)

    def test_translate_text_accepts_token_limit_with_fallback(self):
        fallback = Mock()
        self.translator.translate.side_effect = TranslationRejected(
            'primary refused')
        fallback.translate.return_value = 'fallback result'
        translation = Translation(
            self.translator, self.glossary, fallback, ['cannot translate'],
            token_limit=100)

        self.assertEqual('fallback result', translation.translate_text(0, 'text'))
        fallback.translate.assert_called_once_with('text')

    def test_records_each_fallback_attempt_on_its_own_engine(self):
        primary = Base()
        fallback = Base()
        primary.free = False
        fallback.free = False

        def fail_primary(_text):
            primary._begin_token_request('primary request')
            primary.set_token_usage(8, 0, 8)
            raise TranslationRejected('primary refused')

        def use_fallback(_text):
            fallback._begin_token_request('fallback request')
            fallback.set_token_usage(3, 2, 5)
            return 'fallback result'

        primary.translate = fail_primary
        fallback.translate = use_fallback
        translation = Translation(primary, self.glossary, fallback)

        result = translation.translate_text(0, 'text')

        self.assertEqual('fallback result', result)
        self.assertEqual(13, translation.token_usage['total_tokens'])
        self.assertEqual(0, fallback.consume_token_usage().total_tokens)

    def test_tracks_paid_fallback_when_primary_is_free(self):
        self.translator.free = True
        self.translator.translate.side_effect = TranslationRejected(
            'primary refused')
        fallback = Mock(free=False)
        fallback.translate.return_value = 'fallback result'
        fallback.consume_token_usage.return_value = SimpleNamespace(
            input_tokens=4, output_tokens=2, total_tokens=6,
            estimated=False)
        translation = Translation(
            self.translator, self.glossary, fallback, token_limit=10)

        result = translation.translate_text(0, 'text')

        self.assertEqual('fallback result', result)
        self.assertEqual(6, translation.token_usage['total_tokens'])
        self.assertEqual(10, translation.token_limit)
        fallback.consume_token_usage.assert_called_once_with('fallback result')

    def test_does_not_start_fallback_after_primary_reaches_soft_limit(self):
        def failed_stream():
            yield 'partial'
            raise RuntimeError('stream failed')

        primary_results = (
            RuntimeError('primary failed'),
            '',
            'Sorry, I cannot translate this content.',
            failed_stream(),
        )
        for primary_result in primary_results:
            with self.subTest(primary_result=type(primary_result).__name__):
                primary = Mock(free=False)
                if isinstance(primary_result, Exception):
                    primary.translate.side_effect = primary_result
                else:
                    primary.translate.return_value = primary_result
                primary.max_error_count = 0
                primary.consume_token_usage.return_value = SimpleNamespace(
                    input_tokens=8, output_tokens=2, total_tokens=10,
                    estimated=False)
                fallback = Mock(free=False)
                fallback.translate.return_value = 'fallback result'
                translation = Translation(
                    primary, self.glossary, fallback, ['cannot translate'],
                    token_limit=10)

                with self.assertRaises(TranslationCanceled):
                    translation.translate_text(0, 'text')

                fallback.translate.assert_not_called()

    def test_starts_fallback_when_failed_primary_is_below_soft_limit(self):
        primary = Mock(free=False)
        primary.translate.side_effect = TranslationRejected('primary refused')
        primary.consume_token_usage.return_value = SimpleNamespace(
            input_tokens=7, output_tokens=2, total_tokens=9,
            estimated=False)
        fallback = Mock(free=False)
        fallback.translate.return_value = 'fallback result'
        fallback.consume_token_usage.return_value = SimpleNamespace(
            input_tokens=1, output_tokens=1, total_tokens=2,
            estimated=False)
        translation = Translation(
            primary, self.glossary, fallback, token_limit=10)

        result = translation.translate_text(0, 'text')

        self.assertEqual('fallback result', result)
        fallback.translate.assert_called_once_with('text')

    def test_interrupted_partial_usage_is_estimated_before_fallback(self):
        ClaudeTranslate.set_config({'api_keys': ['a']})
        primary = ClaudeTranslate()
        primary.free = False
        primary.stream = True
        response = Mock()
        response.readline.side_effect = [
            b'data: {"type":"message_start","message":{"usage":'
            b'{"input_tokens":1}}}',
            b'data: {"type":"content_block_delta","delta":'
            b'{"text":"partial"}}',
            RuntimeError('stream failed'),
        ]

        def interrupted_stream(_text):
            primary._begin_token_request('x' * 80)
            return primary.get_result(response)

        primary.translate = interrupted_stream
        fallback = Mock(free=False)
        fallback.translate.return_value = 'fallback result'
        translation = Translation(
            primary, self.glossary, fallback, token_limit=10)

        with self.assertRaises(TranslationCanceled):
            translation.translate_text(0, 'source')

        self.assertTrue(translation.token_usage['estimated'])
        self.assertGreater(translation.token_usage['input_tokens'], 1)
        self.assertGreater(translation.token_usage['output_tokens'], 0)
        self.assertGreaterEqual(translation.token_usage['total_tokens'], 10)
        fallback.translate.assert_not_called()

    def test_translate_text_uses_fallback_when_primary_returns_empty_text(self):
        fallback = Mock()
        self.translator.translate.return_value = '  \n'
        fallback.translate.return_value = 'fallback result'
        translation = Translation(
            self.translator, self.glossary, fallback, ['cannot translate'])

        result = translation.translate_text(0, 'text')

        self.assertEqual('fallback result', result)

    def test_translate_text_uses_fallback_when_primary_stream_is_empty(self):
        fallback = Mock()
        self.translator.translate.return_value = (chunk for chunk in [])
        fallback.translate.return_value = 'fallback result'
        translation = Translation(
            self.translator, self.glossary, fallback, ['cannot translate'])

        result = translation.translate_text(0, 'text')

        self.assertEqual('fallback result', result)

    def test_translate_text_detects_refusal_in_stream(self):
        fallback = Mock()
        self.translator.translate.return_value = (
            chunk for chunk in ['I cannot ', 'translate this'])
        fallback.translate.return_value = 'fallback result'
        translation = Translation(
            self.translator, self.glossary, fallback, ['cannot translate'])

        result = translation.translate_text(0, 'text')

        self.assertEqual('fallback result', result)

    def test_translate_text_fails_after_both_engines_fail(self):
        fallback = Mock()
        self.translator.translate.side_effect = TranslationRejected(
            'primary refused')
        fallback.translate.side_effect = Exception('fallback failed')
        self.translator.request_attempt = 0
        self.translator.max_error_count = 10
        self.translator.match_error.return_value = False
        translation = Translation(
            self.translator, self.glossary, fallback, ['cannot translate'])

        with self.assertRaises(TranslationFailed) as cm:
            translation.translate_text(0, 'text')

        self.assertIn('primary refused', str(cm.exception))
        self.assertIn('fallback failed', str(cm.exception))

    def test_translate_text_does_not_fallback_when_primary_cancels(self):
        fallback = Mock()
        self.translator.translate.side_effect = TranslationCanceled('stop')
        translation = Translation(
            self.translator, self.glossary, fallback, ['cannot translate'])

        with self.assertRaises(TranslationCanceled):
            translation.translate_text(0, 'text')

        fallback.translate.assert_not_called()

    def test_translate_paragraph_records_fallback_engine(self):
        fallback = Mock()
        self.translator.translate.side_effect = TranslationRejected(
            'primary refused')
        fallback.translate.return_value = 'fallback result'
        fallback.name = 'Fallback'
        fallback.merge_enabled = False
        fallback.get_target_lang.return_value = 'zh'
        self.glossary.replace.return_value = 'text'
        self.glossary.restore.return_value = '备用结果'
        self.paragraph.translation = ''
        translation = Translation(
            self.translator, self.glossary, fallback, ['cannot translate'])

        translation.translate_paragraph(self.paragraph)

        self.assertEqual('备用结果', self.paragraph.translation)
        self.assertEqual('Fallback', self.paragraph.engine_name)
        self.assertEqual('zh', self.paragraph.target_lang)

    def test_paragraph_uses_contextual_terms_and_records_quality(self):
        engine = Mock(free=True, supports_prompt_context=True)
        engine.merge_enabled = False
        engine.name = 'Context Engine'
        engine.get_target_lang.return_value = 'zh'
        engine.translate_with_context.return_value = '翻译 API'
        glossary = Glossary(Base.placeholder)
        glossary.load_terms([('API', '接口', 'preferred', [], '')])
        paragraph = Paragraph('id', 'hash', '', 'API', translation='')
        translation = Translation(engine, glossary)

        translation.translate_paragraph(paragraph)

        engine.translate_with_context.assert_called_once()
        self.assertEqual('翻译 API', paragraph.translation)
        self.assertEqual([], paragraph.quality_flags)
        self.assertEqual('clean', paragraph.review_state)

    def test_translate_paragraph_strips_orphaned_repair_marker(self):
        engine = Mock(free=True, supports_prompt_context=False)
        engine.merge_enabled = False
        engine.placeholder = Base.placeholder
        engine.separator = '\n\n'
        engine.name = 'Test Engine'
        engine.get_target_lang.return_value = 'zh'
        engine.translate.return_value = '[[[TRANSLATION]]]\n你好世界'
        glossary = Glossary(Base.placeholder)
        paragraph = Paragraph('id', 'hash', '', 'Hello world', translation='')
        translation = Translation(engine, glossary)

        translation.translate_paragraph(paragraph)

        self.assertEqual('你好世界', paragraph.translation)
        self.assertNotIn('[[[TRANSLATION]]]', paragraph.translation)

    def test_paragraph_repairs_structural_failure_before_restore(self):
        engine = Mock(free=True, supports_prompt_context=True)
        engine.merge_enabled = True
        engine.separator = '\n\n'
        engine.name = 'Context Engine'
        engine.get_target_lang.return_value = 'zh'
        engine.translate.return_value = '{{id_000000}}'
        engine.translate_with_context.return_value = (
            '[[[TRANSLATION]]]\n{{id_000000}}\n\n第二段\n[[[/TRANSLATION]]]')
        glossary = Glossary(Base.placeholder)
        glossary.load_terms([('Acme', '艾克米', 'exact', [], '')])
        paragraph = Paragraph('id', 'hash', '', 'Acme\n\nsecond',
                              translation='')
        translation = Translation(engine, glossary)

        translation.translate_paragraph(paragraph)

        self.assertEqual('艾克米\n\n第二段', paragraph.translation)
        self.assertEqual([], paragraph.quality_flags)
        self.assertTrue(paragraph.quality_details['repaired'])

    def test_structural_repair_keeps_terminology_instruction(self):
        engine = Mock(free=True, supports_prompt_context=True)
        engine.merge_enabled = True
        engine.separator = '\n\n'
        engine.name = 'Context Engine'
        engine.get_target_lang.return_value = 'zh'
        contexts = []

        def capture(content, context):
            contexts.append(context)
            if len(contexts) == 1:
                return 'Acme only'
            return '[[[TRANSLATION]]]\nAcme\n\n第二段\n[[[/TRANSLATION]]]'

        engine.translate_with_context.side_effect = capture
        glossary = Glossary(Base.placeholder)
        glossary.load_terms([('Acme', '艾克米', 'preferred', [], '')])
        paragraph = Paragraph('id', 'hash', '', 'Acme\n\nsecond',
                              translation='')
        translation = Translation(engine, glossary)

        translation.translate_paragraph(paragraph)

        self.assertEqual(2, len(contexts))
        self.assertTrue(contexts[1].system_suffix.startswith(
            ' Translate terminology consistently: Acme -> 艾克米.'))
        self.assertIn('segment_mismatch', contexts[1].system_suffix)
        self.assertEqual('Acme\n\n第二段', paragraph.translation)
        self.assertTrue(paragraph.quality_details['repaired'])

    def test_paragraph_repairs_warning_findings_after_restore(self):
        engine = Mock(free=True, supports_prompt_context=True)
        engine.merge_enabled = False
        engine.name = 'Context Engine'
        engine.get_target_lang.return_value = 'zh'
        engine.translate.return_value = '参见 https://other.test/x 与 30 元。'
        engine.translate_with_context.return_value = (
            '[[[TRANSLATION]]]\n参见 https://example.test/x 与 25 元。'
            '\n[[[/TRANSLATION]]]')
        glossary = Glossary(Base.placeholder)
        paragraph = Paragraph('id', 'hash', '',
                              'See https://example.test/x for 25 yuan.',
                              translation='')
        translation = Translation(engine, glossary)

        translation.translate_paragraph(paragraph)

        self.assertEqual('参见 https://example.test/x 与 25 元。',
                         paragraph.translation)
        self.assertEqual([], paragraph.quality_flags)
        self.assertEqual('clean', paragraph.review_state)
        self.assertTrue(paragraph.quality_details['repaired'])
        self.assertEqual(
            [], paragraph.quality_details[
                'warning_repair_attempts'][0]['findings'])

    def test_paragraph_rejects_warning_repair_that_loses_glossary_term(self):
        engine = Mock(free=True, supports_prompt_context=True)
        engine.merge_enabled = False
        engine.name = 'Context Engine'
        engine.get_target_lang.return_value = 'zh'
        engine.translate.return_value = '{{id_000000}} 有 30 人。'
        engine.translate_with_context.return_value = (
            '[[[TRANSLATION]]]\n有 25 人。\n[[[/TRANSLATION]]]')
        glossary = Glossary(Base.placeholder)
        glossary.load_terms([('Acme', '艾克米', 'exact', [], '')])
        paragraph = Paragraph(
            'id', 'hash', '', 'Acme has 25 people.', translation='')
        translation = Translation(engine, glossary)

        translation.translate_paragraph(paragraph)

        self.assertEqual('艾克米 有 30 人。', paragraph.translation)
        self.assertIn('number_mismatch', paragraph.quality_flags)
        self.assertEqual('needs_review', paragraph.review_state)

    def test_paragraph_repairs_warning_and_preserves_glossary_term(self):
        engine = Mock(free=True, supports_prompt_context=True)
        engine.merge_enabled = False
        engine.name = 'Context Engine'
        engine.get_target_lang.return_value = 'zh'
        engine.translate.return_value = '{{id_000000}} 有 30 人。'
        engine.translate_with_context.return_value = (
            '[[[TRANSLATION]]]\n{{id_000000}} 有 25 人。\n[[[/TRANSLATION]]]')
        glossary = Glossary(Base.placeholder)
        glossary.load_terms([('Acme', '艾克米', 'exact', [], '')])
        paragraph = Paragraph(
            'id', 'hash', '', 'Acme has 25 people.', translation='')
        translation = Translation(engine, glossary)

        translation.translate_paragraph(paragraph)

        self.assertEqual('艾克米 有 25 人。', paragraph.translation)
        self.assertEqual([], paragraph.quality_flags)
        self.assertTrue(paragraph.quality_details['repaired'])

    def test_warning_repair_keeps_terminology_instruction(self):
        engine = Mock(free=True, supports_prompt_context=True)
        engine.merge_enabled = False
        engine.name = 'Context Engine'
        engine.get_target_lang.return_value = 'zh'
        engine.translate.return_value = 'Acme 有 30 人。'
        contexts = []

        def capture(content, context):
            contexts.append(context)
            if len(contexts) == 1:
                return 'Acme 有 30 人。'
            return '[[[TRANSLATION]]]\nAcme 有 25 人。\n[[[/TRANSLATION]]]'

        engine.translate_with_context.side_effect = capture
        glossary = Glossary(Base.placeholder)
        glossary.load_terms([('Acme', '艾克米', 'preferred', [], '')])
        paragraph = Paragraph(
            'id', 'hash', '', 'Acme has 25 people.', translation='')
        translation = Translation(engine, glossary)

        translation.translate_paragraph(paragraph)

        self.assertEqual(2, len(contexts))
        self.assertIn(
            'Translate terminology consistently', contexts[1].system_suffix)
        self.assertIn('number_mismatch', contexts[1].system_suffix)
        self.assertEqual('Acme 有 25 人。', paragraph.translation)
        self.assertTrue(paragraph.quality_details['repaired'])

    def test_paragraph_skips_warning_repair_when_disabled(self):
        engine = Mock(free=True, supports_prompt_context=True)
        engine.merge_enabled = False
        engine.name = 'Context Engine'
        engine.get_target_lang.return_value = 'zh'
        engine.translate.return_value = '参见 https://other.test/x 与 30 元。'
        glossary = Glossary(Base.placeholder)
        paragraph = Paragraph('id', 'hash', '',
                              'See https://example.test/x for 25 yuan.',
                              translation='')
        translation = Translation(
            engine, glossary, warning_repair_enabled=False)

        translation.translate_paragraph(paragraph)

        engine.translate_with_context.assert_not_called()
        self.assertIn('number_mismatch', paragraph.quality_flags)
        self.assertIn('url_mismatch', paragraph.quality_flags)
        self.assertFalse(paragraph.quality_details['repaired'])

    def test_paragraph_skips_warning_repair_without_prompt_support(self):
        engine = Mock(free=True, supports_prompt_context=False)
        engine.merge_enabled = False
        engine.name = 'Plain Engine'
        engine.get_target_lang.return_value = 'zh'
        engine.translate.return_value = '参见 https://other.test/x 与 30 元。'
        glossary = Glossary(Base.placeholder)
        paragraph = Paragraph('id', 'hash', '',
                              'See https://example.test/x for 25 yuan.',
                              translation='')
        translation = Translation(engine, glossary)

        translation.translate_paragraph(paragraph)

        self.assertEqual(1, engine.translate.call_count)
        self.assertIn('number_mismatch', paragraph.quality_flags)
        self.assertIn('url_mismatch', paragraph.quality_flags)

    def test_quality_summary_counts_review_and_repaired_outcomes(self):
        paragraphs = [
            SimpleNamespace(quality_flags=[], quality_details={}),
            SimpleNamespace(quality_flags=['url_mismatch'], quality_details={}),
            SimpleNamespace(quality_flags=['segment_mismatch'],
                            quality_details={'repaired': True}),
            SimpleNamespace(quality_flags=['legacy_profile_unknown'],
                            quality_details={}),
        ]

        summary = self.translation.quality_summary(paragraphs)

        self.assertEqual({
            'clean': 1, 'warning': 2, 'blocking': 1,
            'repaired': 1, 'legacy_imported': 1}, summary)

    @patch(f'{module_name}.get_config')
    def test_factory_applies_engine_token_limit(self, mock_get_config):
        mock_get_config.return_value = {
            'glossary_enabled': False, 'log_translation': False}
        translator = Mock(placeholder=Base.placeholder, token_limit=321)

        translation = get_translation(translator)

        self.assertEqual(321, translation.token_limit)

    def test_accumulates_request_token_usage_and_emits_snapshot(self):
        self.assertTrue(hasattr(self.translation, 'record_token_usage'))
        usage_callback = Mock()
        self.translation.set_token_usage_callback(usage_callback)
        self.translator.free = False
        self.translator.consume_token_usage.return_value = SimpleNamespace(
            input_tokens=12, output_tokens=7, total_tokens=19,
            estimated=False)

        self.translation.record_token_usage(
            self.translator, 'source', 'translation')

        self.assertEqual(19, self.translation.token_usage['total_tokens'])
        usage_callback.assert_called_once_with(self.translation.token_usage)

    def test_does_not_count_free_engine_usage(self):
        self.translator.free = True
        self.translator.consume_token_usage.return_value = SimpleNamespace(
            input_tokens=12, output_tokens=7, total_tokens=19,
            estimated=False)
        usage_callback = Mock()
        self.translation.set_token_usage_callback(usage_callback)

        self.translation.record_token_usage(
            self.translator, 'source', 'translation')

        self.assertEqual(0, self.translation.token_usage['total_tokens'])
        self.translator.consume_token_usage.assert_not_called()
        usage_callback.assert_not_called()

    def test_estimates_when_engine_returns_invalid_usage(self):
        self.translator.free = False
        self.translator.consume_token_usage.return_value = Mock()

        usage = self.translation.record_token_usage(
            self.translator, 'source text', 'translated text')

        self.assertTrue(usage['estimated'])
        self.assertGreater(usage['total_tokens'], 0)

    def test_estimates_input_for_engine_that_bypasses_base_translate(self):
        self.translator.free = False
        self.translator.consume_token_usage.return_value = SimpleNamespace(
            input_tokens=0, output_tokens=4, total_tokens=4,
            estimated=True)

        usage = self.translation.record_token_usage(
            self.translator, 'source text', 'translated text')

        self.assertGreater(usage['input_tokens'], 0)
        self.assertEqual(4, usage['output_tokens'])
        self.assertEqual(
            usage['input_tokens'] + 4, usage['total_tokens'])

    def test_translate_text_records_successful_request_usage(self):
        self.translator.free = False
        self.translator.translate.return_value = 'translated'
        self.translator.consume_token_usage.return_value = SimpleNamespace(
            input_tokens=8, output_tokens=3, total_tokens=11,
            estimated=False)

        result = self.translation.translate_text(0, 'source')

        self.assertEqual('translated', result)
        self.assertEqual(11, self.translation.token_usage['total_tokens'])

    @patch(f'{module_name}.Handler')
    def test_token_limit_forces_serial_requests(self, mock_handler):
        self.translator.free = False
        self.translator.concurrency_limit = 8
        self.translator.request_interval = 0
        translation = Translation(
            self.translator, self.glossary, token_limit=100)
        paragraph = Mock(original='source')

        translation.handle([paragraph])

        self.assertEqual(1, mock_handler.call_args.args[1])

    @patch(f'{module_name}.Handler')
    def test_free_engine_ignores_token_limit(self, mock_handler):
        self.translator.free = True
        self.translator.concurrency_limit = 8
        self.translator.request_interval = 0
        translation = Translation(
            self.translator, self.glossary, token_limit=100)
        paragraph = Mock(original='source')

        translation.handle([paragraph])

        self.assertEqual(0, translation.token_limit)
        self.assertEqual(8, mock_handler.call_args.args[1])

    def test_stops_before_next_paragraph_after_soft_limit(self):
        self.translator.free = False
        self.translator.concurrency_limit = 4
        self.translator.request_interval = 0
        self.translator.merge_enabled = False
        self.translator.name = 'Paid Engine'
        self.translator.get_target_lang.return_value = 'zh'
        self.translator.translate.return_value = 'translated'
        self.translator.consume_token_usage.return_value = SimpleNamespace(
            input_tokens=7, output_tokens=3, total_tokens=10,
            estimated=False)
        self.glossary.replace.side_effect = lambda text: text
        self.glossary.restore.side_effect = lambda text: text
        paragraphs = [
            Mock(row=1, original='first', translation=''),
            Mock(row=2, original='second', translation=''),
        ]
        translation = Translation(
            self.translator, self.glossary, token_limit=10)

        completed = translation.handle(paragraphs)

        self.assertFalse(completed)
        self.translator.translate.assert_called_once_with('first')
        self.assertEqual('translated', paragraphs[0].translation)
        self.assertEqual('', paragraphs[1].translation)
        self.assertTrue(translation.token_usage['reached'])

    def test_finishes_when_last_paragraph_reaches_soft_limit(self):
        self.translator.free = False
        self.translator.concurrency_limit = 4
        self.translator.request_interval = 0
        self.translator.merge_enabled = False
        self.translator.name = 'Paid Engine'
        self.translator.get_target_lang.return_value = 'zh'
        self.translator.translate.return_value = 'translated'
        self.translator.consume_token_usage.return_value = SimpleNamespace(
            input_tokens=7, output_tokens=3, total_tokens=10,
            estimated=False)
        self.glossary.replace.side_effect = lambda text: text
        self.glossary.restore.side_effect = lambda text: text
        paragraph = Mock(row=1, original='only', translation='')
        translation = Translation(
            self.translator, self.glossary, token_limit=10)

        completed = translation.handle([paragraph])

        self.assertTrue(completed)
        self.assertEqual('translated', paragraph.translation)
        self.assertTrue(translation.token_usage['reached'])

    def test_failed_only_request_reaching_limit_is_incomplete(self):
        self.translator.free = False
        self.translator.concurrency_limit = 1
        self.translator.request_interval = 0
        self.translator.translate.side_effect = RuntimeError('request failed')
        self.translator.consume_token_usage.return_value = SimpleNamespace(
            input_tokens=10, output_tokens=0, total_tokens=10,
            estimated=True)
        paragraph = Mock(row=1, original='only', translation='')
        translation = Translation(
            self.translator, self.glossary, token_limit=10)

        completed = translation.handle([paragraph])

        self.assertFalse(completed)
        self.assertTrue(translation.token_usage['reached'])

    def test_stream_failure_reaching_limit_stops_before_next_paragraph(self):
        self.translator.free = False
        self.translator.concurrency_limit = 1
        self.translator.request_interval = 0
        self.translator.merge_enabled = False
        self.translator.consume_token_usage.return_value = SimpleNamespace(
            input_tokens=7, output_tokens=3, total_tokens=10,
            estimated=False)
        self.glossary.replace.side_effect = lambda text: text

        def failed_stream():
            yield 'partial'
            raise RuntimeError('stream failed')

        self.translator.translate.side_effect = lambda _: failed_stream()
        paragraphs = [
            Mock(row=1, original='first', translation=''),
            Mock(row=2, original='second', translation=''),
        ]
        translation = Translation(
            self.translator, self.glossary, token_limit=10)

        completed = translation.handle(paragraphs)

        self.assertFalse(completed)
        self.translator.translate.assert_called_once_with('first')
        self.assertEqual('', paragraphs[1].translation)

    def test_set_fresh(self):
        self.assertFalse(self.translation.fresh)
        self.translation.set_fresh(True)
        self.assertTrue(self.translation.fresh)

    def test_set_batch(self):
        self.assertFalse(self.translation.batch)
        self.translation.set_batch(True)
        self.assertTrue(self.translation.batch)

    def test_set_progress(self):
        self.assertIs(dummy, self.translation.progress)
        mock_progress = Mock()
        self.translation.set_progress(mock_progress)
        self.assertIs(mock_progress, self.translation.progress)

    def test_set_log(self):
        self.assertIs(dummy, self.translation.log)
        mock_log = Mock()
        self.translation.set_logging(mock_log)
        self.assertIs(mock_log, self.translation.log)

    def test_set_streaming(self):
        self.assertIs(dummy, self.translation.streaming)
        self.translation.set_streaming(self.streaming)
        self.assertIs(self.streaming, self.translation.streaming)

    def test_set_callback(self):
        self.assertIs(dummy, self.translation.callback)
        mock_callback = Mock()
        self.translation.set_callback(mock_callback)
        self.assertIs(mock_callback, self.translation.callback)

    def test_cancel_request(self):
        self.assertIs(dummy, self.translation.cancel_request)
        self.translation.set_cancel_request(self.cancel_request)
        self.assertIs(self.cancel_request, self.translation.cancel_request)

    def test_need_stop(self):
        self.translator.max_error_count = 0
        self.assertFalse(self.translation.need_stop())

        self.translator.max_error_count = 1
        self.translation.abort_count = 1
        self.assertTrue(self.translation.need_stop())

        self.translator.max_error_count = 1
        self.translation.abort_count = 2
        self.assertTrue(self.translation.need_stop())

    def test_translate_text_first_cancel(self):
        self.translation.cancel_request = self.cancel_request
        self.cancel_request.return_value = True
        self.assertRaises(
            TranslationCanceled, self.translation.translate_text, 0, 'test')
        self.assertEqual(1, self.cancel_request.call_count)

    def test_translate_text_second_cancel(self):
        self.translator.translate.side_effect = Exception
        self.translation.cancel_request = self.cancel_request
        self.cancel_request.side_effect = [False, True]
        self.assertRaises(
            TranslationCanceled, self.translation.translate_text, 0, 'test')
        self.assertEqual(2, self.cancel_request.call_count)

    @patch.object(Translation, 'need_stop', lambda self: True)
    def test_translate_text_need_cancel(self):
        self.translation.translator.translate.side_effect = Exception
        self.translation.cancel_request = self.cancel_request
        self.cancel_request.return_value = False
        self.assertRaises(
            TranslationCanceled, self.translation.translate_text, 0, 'text')

    @patch.object(Translation, 'need_stop', lambda self: False)
    @patch(f'{module_name}.traceback_error')
    @patch(f'{module_name}.time')
    def test_translate_text_retry_failed_translation(self, mock_time, mock_te):
        mock_te.return_value = 'test error trackback'
        self.translation.translator.match_error.return_value = False
        self.translation.translator.translate.side_effect = Exception(
            'network error')
        self.translation.log = self.log
        self.translation.cancel_request = self.cancel_request
        self.translator.request_attempt = 5

        with self.assertRaises(TranslationFailed) as cm:
            self.translation.translate_text(0, 'text')

        self.assertEqual(
            str(cm.exception),
            'Failed to retrieve data from translate engine API.\n'
            'network error')
        self.assertEqual(5, self.log.call_count)
        log_text = (
            '══════════════════════════════════════\n'
            'Row: 0\n'
            'Original: text\n'
            '┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈\n'
            'Status: Failed 1 times / Sleeping for 5 seconds\n'
            '┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈\n'
            'Error: test error trackback')
        self.log.assert_any_call(log_text, True)
        mock_time.sleep.assert_has_calls([
            call(5), call(10), call(15), call(20), call(25)])
        self.assertEqual(6, self.translation.abort_count)

    @patch.object(Translation, 'need_stop', lambda self: False)
    @patch(f'{module_name}.traceback_error')
    @patch(f'{module_name}._monotonic')
    @patch(f'{module_name}.time')
    def test_translate_text_retries_rate_limit_even_when_match_error_is_true(
            self, mock_time, mock_monotonic, mock_te):
        now = [100.0]
        mock_monotonic.side_effect = lambda: now[0]

        def fake_sleep(seconds):
            now[0] += seconds

        mock_time.sleep.side_effect = fake_sleep
        mock_te.return_value = 'traceback'
        self.translator.request_attempt = 3
        self.translator.match_error.return_value = True
        self.translator.translate.side_effect = [
            Exception('HTTP Error 429: Too Many Requests'),
            Exception('RESOURCE_EXHAUSTED'),
            'ok',
        ]

        result = self.translation.translate_text(0, 'text')

        self.assertEqual('ok', result)
        self.assertEqual(0, self.translation.abort_count)
        mock_time.sleep.assert_has_calls([call(10), call(20)])

        self.translator.translate.side_effect = Exception(
            'HTTP Error 401: Unauthorized')
        with self.assertRaises(TranslationCanceled):
            self.translation.translate_text(0, 'text')

        self.translator.translate.side_effect = Exception(
            '{"code": "insufficient_quota"}')
        with self.assertRaises(TranslationCanceled):
            self.translation.translate_text(0, 'text')

    @patch(f'{module_name}._monotonic')
    @patch(f'{module_name}.time')
    def test_concurrent_rate_limit_burst_retries_without_premature_cancel(
            self, mock_time, mock_monotonic):
        import threading
        clock_lock = threading.Lock()
        now = [100.0]

        def fake_monotonic():
            with clock_lock:
                return now[0]

        def fake_sleep(seconds):
            with clock_lock:
                now[0] += seconds

        mock_monotonic.side_effect = fake_monotonic
        mock_time.sleep.side_effect = fake_sleep

        self.translator.free = True
        self.translator.concurrency_limit = 0
        self.translator.request_interval = 0.0
        self.translator.request_attempt = 2
        self.translator.max_error_count = 10
        self.translator.merge_enabled = False
        self.translator.placeholder = Base.placeholder
        self.translator.name = 'Burst Engine'
        self.translator.get_target_lang.return_value = 'zh'
        self.translator.match_error.return_value = False
        self.glossary.replace.side_effect = lambda text: text
        self.glossary.restore.side_effect = lambda text: text

        attempts = {}
        lock = threading.Lock()

        def flaky_translate(text):
            with lock:
                attempts[text] = attempts.get(text, 0) + 1
                count = attempts[text]
            if count == 1:
                raise Exception('HTTP Error 429: Too Many Requests')
            return f'zh:{text}'

        self.translator.translate.side_effect = flaky_translate
        paragraphs = [
            Paragraph(f'id_{i}', f'hash_{i}', '', f'text_{i}', translation='')
            for i in range(12)]
        translation = Translation(self.translator, self.glossary)

        completed = translation.handle(paragraphs)

        self.assertTrue(completed)
        self.assertTrue(all(p.error is None for p in paragraphs))
        self.assertEqual(
            [f'zh:text_{i}' for i in range(12)],
            [p.translation for p in paragraphs])

    @patch(f'{module_name}._monotonic')
    @patch(f'{module_name}.time')
    def test_warning_repair_waits_for_rate_limit_cooldown_before_retry(
            self, mock_time, mock_monotonic):
        now = [100.0]
        mock_monotonic.side_effect = lambda: now[0]

        def fake_sleep(seconds):
            now[0] += seconds

        mock_time.sleep.side_effect = fake_sleep

        engine = Mock(free=True, supports_prompt_context=True)
        engine.merge_enabled = False
        engine.placeholder = Base.placeholder
        engine.name = 'Context Engine'
        engine.get_target_lang.return_value = 'zh'
        engine.translate.return_value = '有 30 人。'
        engine.translate_with_context.side_effect = [
            Exception('HTTP Error 429: Too Many Requests (Retry-After: 5)'),
            '[[[TRANSLATION]]]\n有 25 人。\n[[[/TRANSLATION]]]',
        ]
        glossary = Glossary(Base.placeholder)
        paragraph = Paragraph(
            'id', 'hash', '', 'There are 25 people.', translation='')
        translation = Translation(engine, glossary)

        translation.translate_paragraph(paragraph)

        self.assertEqual('有 25 人。', paragraph.translation)
        self.assertTrue(paragraph.quality_details['repaired'])
        self.assertGreaterEqual(mock_time.sleep.call_count, 1)

    @patch(f'{module_name}._monotonic')
    @patch(f'{module_name}.time')
    def test_translate_text_respects_shared_cooldown_on_retry_and_5xx(
            self, mock_time, mock_monotonic):
        now = [100.0]
        mock_monotonic.side_effect = lambda: now[0]

        def fake_sleep(seconds):
            now[0] += seconds

        mock_time.sleep.side_effect = fake_sleep

        self.translator.request_attempt = 2
        self.translator.max_error_count = 10
        self.translator.match_error.return_value = False
        calls = 0

        def side_effect(_text):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise Exception('HTTP Error 502: Bad Gateway')
            if calls == 2:
                # Peer worker triggers a longer cooldown while we are retrying.
                self.translation._record_rate_limit(12)
                raise Exception('timed out')
            return 'ok'

        self.translator.translate.side_effect = side_effect

        result = self.translation.translate_text(0, 'text')

        self.assertEqual('ok', result)
        self.assertGreaterEqual(now[0], 117.0)

    @patch(f'{module_name}._monotonic')
    @patch(f'{module_name}.time')
    def test_repair_translator_cools_down_on_5xx_and_timeout(
            self, mock_time, mock_monotonic):
        now = [100.0]
        mock_monotonic.side_effect = lambda: now[0]

        def fake_sleep(seconds):
            now[0] += seconds

        mock_time.sleep.side_effect = fake_sleep

        engine = Mock(free=True, supports_prompt_context=True)
        engine.merge_enabled = False
        engine.placeholder = Base.placeholder
        engine.name = 'Context Engine'
        engine.get_target_lang.return_value = 'zh'
        engine.translate.return_value = '有 30 人。'
        engine.translate_with_context.side_effect = [
            Exception('HTTP Error 503: Service Unavailable'),
            '[[[TRANSLATION]]]\n有 25 人。\n[[[/TRANSLATION]]]',
        ]
        glossary = Glossary(Base.placeholder)
        paragraph = Paragraph(
            'id', 'hash', '', 'There are 25 people.', translation='')
        translation = Translation(engine, glossary)

        translation.translate_paragraph(paragraph)

        self.assertEqual('有 25 人。', paragraph.translation)
        self.assertTrue(paragraph.quality_details['repaired'])
        self.assertGreaterEqual(now[0], 105.0)

    def test_translate_cancel_due_to_fatal_error(self):
        pass

    def test_translate_paragraph_cancel(self):
        self.translation.cancel_request = self.cancel_request
        self.cancel_request.return_value = True
        self.assertRaises(
            TranslationCanceled,
            self.translation.translate_paragraph,
            self.paragraph)
        self.assertEqual(1, self.cancel_request.call_count)

    def test_translate_paragraph_cached(self):
        self.paragraph.translation = '你好世界'
        self.translation.translate_paragraph(self.paragraph)

        self.assertTrue(self.paragraph.is_cache)

    def test_translate_paragraph_rejects_cached_provider_safety_sentinel(self):
        self.paragraph.translation = ' User Safety: safe\n'
        self.translator.translate.return_value = '你好世界'
        self.glossary.restore.return_value = '你好世界'
        self.translator.name = 'Google'
        self.translator.get_target_lang.return_value = 'zh'

        self.translation.translate_paragraph(self.paragraph)

        self.assertEqual('你好世界', self.paragraph.translation)
        self.assertFalse(self.paragraph.is_cache)
        self.translator.translate.assert_called_once()

    def test_translate_paragraph_fresh(self):
        self.translation.set_fresh(True)
        self.translation.set_streaming(self.streaming)
        self.paragraph.translation = '你好世界'
        self.translator.translate.return_value = '你好世界'
        self.glossary.restore.return_value = '你好呀世界'
        self.translator.name = 'Google'
        self.translator.get_target_lang.return_value = 'zh'
        self.translation.translate_paragraph(self.paragraph)

        self.streaming.assert_has_calls([call(''), call('Translating...')])
        self.glossary.restore.assert_called_with('你好世界')

        self.assertEqual('你好呀世界', self.paragraph.translation)
        self.assertEqual('Google', self.paragraph.engine_name)
        self.assertEqual('zh', self.paragraph.target_lang)
        self.assertFalse(self.paragraph.is_cache)

    @patch(f'{module_name}.time')
    def test_translate_paragraph_streaming(self, mock_time):
        self.translation.set_streaming(self.streaming)
        self.translator.translate.return_value = (i for i in '你好世界')
        self.translator.name = 'Google'
        self.translator.get_target_lang.return_value = 'zh'
        self.glossary.restore.return_value = '你好呀世界'
        self.paragraph.translation = ''
        self.translation.total = 1
        self.translation.translate_paragraph(self.paragraph)

        self.streaming.assert_has_calls([
            call(''), call('Translating...'), call(''), call('你'),
            call('好'), call('世'), call('界')])
        # Chunks are shown as they arrive, without an artificial delay.
        mock_time.sleep.assert_not_called()

        self.assertEqual('你好呀世界', self.paragraph.translation)

        # More than one paragraph to translate.
        self.streaming.reset_mock()
        mock_time.reset_mock()
        self.paragraph.translation = ''
        self.translation.total = 2
        self.translation.translate_paragraph(self.paragraph)

        self.streaming.assert_has_calls([call(''), call('Translating...')])
        mock_time.sleep.assert_not_called()

        self.assertEqual('你好呀世界', self.paragraph.translation)

    def test_translate_paragraph_without_merge_enabled(self):
        self.translation.set_fresh(True)
        self.translator.merge_enabled = False

        self.translation.translate_paragraph(self.paragraph)

        self.paragraph.do_aligment.assert_not_called()

    def test_translate_paragraph_with_merge_enabled(self):
        self.translation.set_fresh(True)
        self.translator.separator = '\n\n'
        self.translator.merge_enabled = True

        self.translation.translate_paragraph(self.paragraph)

        self.paragraph.do_aligment.assert_not_called()


class TestGetTranslation(unittest.TestCase):
    def test_cache_identity_keeps_legacy_key_and_profiles_fallback(self):
        primary = Mock()
        primary.name = 'Primary'
        primary.cache_profile.return_value = {'engine': 'Primary'}
        fallback = Mock()
        fallback.name = 'Fallback'
        fallback.cache_profile.return_value = {'engine': 'Fallback'}
        config = Mock()
        config.get.side_effect = lambda key, default=None: {
            'glossary_enabled': False,
            'glossary_path': None,
            'fallback_refusal_keywords': ['cannot translate'],
            'structural_repair_enabled': True,
            'structural_repair_attempts': 2,
        }.get(key, default)

        with TemporaryDirectory() as directory, \
                patch(f'{module_name}.get_fallback_translator',
                      return_value=fallback):
            source = Path(directory) / 'book.epub'
            source.write_bytes(b'book')
            identity = build_translation_cache_identity(
                str(source), primary, 'English', 'Chinese', '1800', '',
                config)

        self.assertEqual(
            uid(str(source) + 'Primary' + 'Chinese' + '1800'),
            identity.legacy_value)
        self.assertEqual(64, len(identity.source_sha256))
        self.assertNotEqual('', identity.profile_sha256)
        self.assertNotEqual('', identity.value)

    def build_translation_with_limits(
            self, primary_free, primary_limit, fallback_free, fallback_limit):
        config = Mock()
        config.get.side_effect = lambda key: {
            'fallback_engine': 'Fallback',
            'fallback_refusal_keywords': [],
            'glossary_enabled': False,
            'log_translation': False,
        }.get(key)
        primary = Mock(placeholder=Base.placeholder)
        primary.name = 'Primary'
        primary.source_lang = 'English'
        primary.target_lang = 'Chinese'
        primary.free = primary_free
        primary.token_limit = primary_limit
        fallback = Mock()
        fallback.name = 'Fallback'
        fallback.free = fallback_free
        fallback.token_limit = fallback_limit

        with patch(f'{module_name}.get_config', return_value=config), \
                patch(f'{module_name}.get_engine_class'), \
                patch(f'{module_name}.get_translator', return_value=fallback):
            translation = get_translation(primary)
        return translation, primary, fallback

    @patch(f'{module_name}.get_config')
    def test_custom_engine_classes_keep_independent_configuration(
            self, mock_get_config):
        custom_engines = {
            name: '{{"name":"{}","languages":{{"English":"en"}},'
            '"request":{{"url":"https://{}.example"}},'
            '"response":"response"}}'.format(name, name.lower())
            for name in ('Primary Custom', 'Fallback Custom')}
        config = mock_get_config.return_value
        config.get.side_effect = lambda key: {
            'custom_engines': custom_engines,
            'engine_preferences': {},
        }.get(key)

        primary_class = get_engine_class('Primary Custom')
        fallback_class = get_engine_class('Fallback Custom')

        self.assertIsNot(primary_class, fallback_class)
        self.assertEqual('Primary Custom', primary_class.name)
        self.assertEqual('Fallback Custom', fallback_class.name)

    @patch(f'{module_name}.get_translator')
    @patch(f'{module_name}.get_engine_class')
    @patch(f'{module_name}.get_config')
    def test_builds_configured_fallback_engine(
            self, mock_get_config, mock_get_engine_class,
            mock_get_translator):
        config = mock_get_config.return_value
        config.get.side_effect = lambda key: {
            'fallback_engine': 'Fallback',
            'fallback_refusal_keywords': ['cannot translate', '无法翻译'],
            'log_translation': False,
        }.get(key)
        primary = Mock()
        primary.name = 'Primary'
        primary.source_lang = 'English'
        primary.target_lang = 'Chinese'
        primary.free = False
        primary.token_limit = 0
        fallback_class = Mock()
        fallback = Mock()
        fallback.free = False
        fallback.token_limit = 0
        mock_get_engine_class.return_value = fallback_class
        mock_get_translator.return_value = fallback

        translation = get_translation(primary)

        mock_get_engine_class.assert_called_once_with('Fallback')
        mock_get_translator.assert_called_once_with(fallback_class)
        fallback.set_source_lang.assert_called_once_with('English')
        fallback.set_target_lang.assert_called_once_with('Chinese')
        self.assertIs(fallback, translation.fallback_translator)
        self.assertEqual(
            ['cannot translate', '无法翻译'],
            translation.refusal_keywords)

    def test_factory_uses_paid_fallback_limit_for_free_primary(self):
        translation, _, _ = self.build_translation_with_limits(
            primary_free=True, primary_limit=0,
            fallback_free=False, fallback_limit=120)

        self.assertEqual(120, translation.token_limit)

    def test_factory_uses_paid_primary_limit_for_free_fallback(self):
        translation, _, _ = self.build_translation_with_limits(
            primary_free=False, primary_limit=220,
            fallback_free=True, fallback_limit=0)

        self.assertEqual(220, translation.token_limit)

    def test_factory_uses_minimum_positive_limit_when_both_are_paid(self):
        translation, _, _ = self.build_translation_with_limits(
            primary_free=False, primary_limit=300,
            fallback_free=False, fallback_limit=125)

        self.assertEqual(125, translation.token_limit)

    def test_factory_ignores_unlimited_paid_participant(self):
        translation, _, _ = self.build_translation_with_limits(
            primary_free=False, primary_limit=0,
            fallback_free=False, fallback_limit=125)

        self.assertEqual(125, translation.token_limit)

    def test_factory_is_unlimited_when_all_paid_participants_are_unlimited(self):
        translation, _, _ = self.build_translation_with_limits(
            primary_free=False, primary_limit=0,
            fallback_free=False, fallback_limit=0)

        self.assertEqual(0, translation.token_limit)

    def test_paid_fallback_usage_reaches_limit_for_free_primary(self):
        translation, _, fallback = self.build_translation_with_limits(
            primary_free=True, primary_limit=0,
            fallback_free=False, fallback_limit=10)
        fallback.consume_token_usage.return_value = SimpleNamespace(
            input_tokens=6, output_tokens=5, total_tokens=11,
            estimated=False)

        translation.record_token_usage(fallback, 'source', 'translation')

        self.assertEqual(10, translation.token_limit)
        self.assertTrue(translation.token_usage['reached'])

    @patch(f'{module_name}.get_translator')
    @patch(f'{module_name}.get_engine_class')
    @patch(f'{module_name}.get_config')
    def test_ignores_fallback_when_it_matches_primary(
            self, mock_get_config, mock_get_engine_class,
            mock_get_translator):
        config = mock_get_config.return_value
        config.get.side_effect = lambda key: {
            'fallback_engine': 'Primary',
            'fallback_refusal_keywords': ['cannot translate'],
            'log_translation': False,
        }.get(key)
        primary = Mock()
        primary.name = 'Primary'
        primary.token_limit = 0

        translation = get_translation(primary)

        mock_get_engine_class.assert_not_called()
        mock_get_translator.assert_not_called()
        self.assertIsNone(translation.fallback_translator)
