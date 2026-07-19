import unittest
from types import SimpleNamespace
from unittest.mock import patch

from .. import advanced
from ..advanced import AdvancedTranslation, PreparationWorker, TranslationWorker
from ..components import chatgpt, engine
from ..components.chatgpt import ChatgptBatchTranslationManager
from ..components.engine import EngineTester
from .. import setting
from ..setting import TranslationSetting


class RecordingThread:
    def __init__(self, name, events):
        self.name = name
        self.events = events

    def quit(self):
        self.events.append((self.name, 'quit'))

    def wait(self):
        self.events.append((self.name, 'wait'))


class RecordingDialog:
    @staticmethod
    def done(dialog, reason):
        dialog.events.append(('dialog', 'done', reason))


class TestDialogThreadOwnership(unittest.TestCase):
    def test_worker_threads_are_not_shared_class_attributes(self):
        thread_attributes = {
            AdvancedTranslation: (
                'preparation_thread', 'trans_thread', 'editor_thread'),
            ChatgptBatchTranslationManager: ('batch_thread',),
            EngineTester: ('usage_thread', 'translation_thread'),
            TranslationSetting: ('model_thread',),
        }

        for dialog_class, attributes in thread_attributes.items():
            for attribute in attributes:
                with self.subTest(dialog=dialog_class.__name__,
                                  attribute=attribute):
                    self.assertNotIn(attribute, dialog_class.__dict__)


class TestWorkerExceptionCleanup(unittest.TestCase):
    def test_preparation_success_resets_state_before_completion(self):
        class Ebook:
            source_lang = 'English'
            target_lang = 'Chinese'
            target_direction = 'ltr'
            encoding = 'utf-8'
            title = 'Test ebook'

            def get_input_path(self):
                return '/tmp/test.epub'

        element_handler = SimpleNamespace(get_merge_length=lambda: 0)
        cache = SimpleNamespace(
            is_fresh=lambda: False,
            is_persistence=lambda: True,
        )
        engine_class = SimpleNamespace(
            placeholder='placeholder', separator='separator', name='engine')
        worker = PreparationWorker(engine_class, Ebook())
        completions = []
        worker.finished.connect(
            lambda cache_id: completions.append(
                (cache_id, worker.on_working)))

        with patch.object(advanced, 'get_element_handler',
                          return_value=element_handler), \
                patch.object(advanced, 'get_cache', return_value=cache), \
                patch.object(advanced, 'uid', return_value='cache-id'), \
                patch.object(advanced.time, 'sleep'):
            worker.prepare_ebook_data()

        self.assertFalse(worker.on_working)
        self.assertEqual([('cache-id', False)], completions)

    def test_preparation_exception_resets_state_and_closes_with_error(self):
        class FailingEbook:
            def get_input_path(self):
                raise RuntimeError('unexpected preparation failure')

        worker = PreparationWorker(SimpleNamespace(), FailingEbook())
        progress = []
        details = []
        close_events = []
        worker.progress.connect(progress.append)
        worker.progress_detail.connect(details.append)
        worker.close.connect(
            lambda reason: close_events.append((reason, worker.on_working)))

        with patch.object(advanced, 'traceback_error',
                          return_value='preparation traceback'):
            try:
                worker.prepare_ebook_data()
            except Exception as error:
                self.fail('preparation exception escaped: %s' % error)

        self.assertFalse(worker.on_working)
        self.assertEqual([100], progress)
        self.assertEqual(['\npreparation traceback'], details)
        self.assertEqual([(1, False)], close_events)

    def test_translation_exception_resets_state_and_emits_completion(self):
        ebook = SimpleNamespace(source_lang='English', target_lang='Chinese')
        worker = TranslationWorker(SimpleNamespace(), ebook)
        log_entries = []
        completions = []
        worker.logging.connect(
            lambda message, is_error: log_entries.append(
                (message, is_error)))
        worker.finished.connect(
            lambda: completions.append(('finished', worker.on_working)))

        with patch.object(advanced, 'get_translator',
                          side_effect=RuntimeError('translator failure')), \
                patch.object(advanced, 'traceback_error',
                             return_value='translation traceback'):
            try:
                worker.translate_paragraphs([])
            except Exception as error:
                self.fail('translation exception escaped: %s' % error)

        self.assertFalse(worker.on_working)
        self.assertFalse(worker.token_limit_reached)
        self.assertEqual([('translation traceback', True)], log_entries)
        self.assertEqual([('finished', False)], completions)

    def test_translation_preserves_token_limit_completion_state(self):
        class Translator:
            def set_source_lang(self, language):
                self.source_lang = language

            def set_target_lang(self, language):
                self.target_lang = language

        class Translation:
            def set_fresh(self, fresh):
                self.fresh = fresh

            def set_logging(self, callback):
                self.logging = callback

            def set_streaming(self, callback):
                self.streaming = callback

            def set_callback(self, callback):
                self.callback = callback

            def set_token_usage_callback(self, callback):
                self.token_usage = callback

            def set_cancel_request(self, callback):
                self.cancel_request = callback

            def handle(self, paragraphs):
                self.paragraphs = paragraphs
                return False

        ebook = SimpleNamespace(source_lang='English', target_lang='Chinese')
        worker = TranslationWorker(SimpleNamespace(), ebook)
        completions = []
        worker.finished.connect(lambda: completions.append('finished'))

        with patch.object(advanced, 'get_translator',
                          return_value=Translator()), \
                patch.object(advanced, 'get_translation',
                             return_value=Translation()):
            worker.translate_paragraphs(['paragraph'])

        self.assertFalse(worker.on_working)
        self.assertTrue(worker.token_limit_reached)
        self.assertEqual(['finished'], completions)


class TestDialogShutdown(unittest.TestCase):
    def test_advanced_dialog_stops_threads_before_done(self):
        events = []
        dialog = SimpleNamespace(
            events=events,
            terminate_preparework=lambda: True,
            terminate_translation=lambda: True,
            preparation_thread=RecordingThread('preparation', events),
            trans_thread=RecordingThread('translation', events),
            editor_thread=RecordingThread('editor', events),
            cache=None,
        )

        with patch.object(advanced, 'QDialog', RecordingDialog):
            AdvancedTranslation.done(dialog, 5)

        self.assertEqual([
            ('preparation', 'quit'),
            ('preparation', 'wait'),
            ('translation', 'quit'),
            ('translation', 'wait'),
            ('editor', 'quit'),
            ('editor', 'wait'),
            ('dialog', 'done', 5),
        ], events)

    def test_batch_dialog_stops_thread_before_done_without_parent(self):
        events = []
        dialog = SimpleNamespace(
            events=events,
            batch_thread=RecordingThread('batch', events),
            parent=lambda: None,
        )

        with patch.object(chatgpt, 'QDialog', RecordingDialog):
            try:
                ChatgptBatchTranslationManager.done(dialog, 7)
            except Exception as error:
                self.fail('batch dialog shutdown failed: %s' % error)

        self.assertEqual([
            ('batch', 'quit'),
            ('batch', 'wait'),
            ('dialog', 'done', 7),
        ], events)

    def test_engine_tester_stops_threads_before_done(self):
        events = []
        dialog = SimpleNamespace(
            events=events,
            usage_thread=RecordingThread('usage', events),
            translation_thread=RecordingThread('translation', events),
        )

        with patch.object(engine, 'QDialog', RecordingDialog):
            EngineTester.done(dialog, 3)

        self.assertEqual([
            ('usage', 'quit'),
            ('usage', 'wait'),
            ('translation', 'quit'),
            ('translation', 'wait'),
            ('dialog', 'done', 3),
        ], events)

    def test_settings_dialog_stops_thread_before_done(self):
        events = []
        dialog = SimpleNamespace(
            events=events,
            model_thread=RecordingThread('model', events),
        )

        with patch.object(setting, 'QDialog', RecordingDialog):
            TranslationSetting.done(dialog, 9)

        self.assertEqual([
            ('model', 'quit'),
            ('model', 'wait'),
            ('dialog', 'done', 9),
        ], events)
