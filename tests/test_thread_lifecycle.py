import subprocess
import sys
import time
import unittest
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from qt.core import Qt  # type: ignore

from .. import advanced
from ..advanced import AdvancedTranslation, PreparationWorker, TranslationWorker
from ..components import chatgpt, engine
from ..components.chatgpt import ChatgptBatchTranslationManager
from ..components.engine import EngineTester, EngineWorker
from ..lib.fingerprint import QUALITY_PIPELINE_VERSION
from .. import setting
from ..setting import TranslationSetting


@contextmanager
def materialized_probe_script(filename):
    content = files(__package__).joinpath(filename).read_bytes()
    with TemporaryDirectory(prefix='ebook-translator-qt-probe-') as temp_dir:
        probe_path = Path(temp_dir) / filename
        probe_path.write_bytes(content)
        yield probe_path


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

    def test_late_constructor_failures_do_not_leave_running_threads(self):
        with materialized_probe_script('qt_constructor_probe.py') as probe_path:
            for dialog_name in ('advanced', 'batch', 'engine', 'setting'):
                with self.subTest(dialog=dialog_name):
                    result = subprocess.run(
                        [sys.executable, '-e', str(probe_path), '--',
                         dialog_name],
                        cwd=probe_path.parent,
                        capture_output=True,
                        text=True,
                        timeout=10,
                    )
                    output = result.stdout + result.stderr
                    self.assertEqual(0, result.returncode, output)
                    self.assertIn(
                        'constructor-failure-cleanup-ok:%s' % dialog_name,
                        output)


class TestWorkerExceptionCleanup(unittest.TestCase):
    def test_preparation_records_current_quality_pipeline_version(self):
        class Ebook:
            source_lang = 'English'
            target_lang = 'Chinese'
            target_direction = 'ltr'
            encoding = 'utf-8'
            input_format = 'epub'
            title = 'Test ebook'

            def get_input_path(self):
                return '/tmp/test.epub'

        element_handler = Mock()
        element_handler.get_merge_length.return_value = 0
        element_handler.prepare_original.return_value = []
        identity = SimpleNamespace(
            value='cache-id', legacy_value='legacy-id',
            source_sha256='source-sha', profile_sha256='profile-sha')
        cache = Mock()
        cache.is_fresh.return_value = True
        cache.is_persistence.return_value = True
        translator = Mock(
            placeholder='placeholder', separator='separator', name='engine')
        worker = PreparationWorker(SimpleNamespace(name='engine'), Ebook())

        with patch.object(advanced, 'get_element_handler',
                          return_value=element_handler), \
                patch.object(advanced, 'get_translator',
                             return_value=translator), \
                patch.object(advanced, 'build_translation_cache_identity',
                             return_value=identity), \
                patch.object(advanced, 'get_cache', return_value=cache), \
                patch.object(advanced, 'extract_item', return_value=[]):
            self.assertEqual('cache-id', worker._perform_work())

        cache.set_info.assert_any_call(
            'quality_pipeline_version', str(QUALITY_PIPELINE_VERSION))

    def test_engine_usage_handoff_is_success_only_and_balances_counters(self):
        class Translator:
            def __init__(self, fail=False):
                self.fail = fail
                self.usage_calls = 0
                self.states = []

            def translate(self, text):
                if self.fail:
                    raise RuntimeError('translation failed')
                return text

            def get_usage(self):
                self.usage_calls += 1
                self.states.append((
                    translate_worker.on_working,
                    usage_worker.on_working,
                ))

        translator = Translator()
        translate_worker = EngineWorker(translator)
        usage_worker = EngineWorker(translator)
        translate_worker.complete.connect(
            usage_worker.request_usage,
            Qt.ConnectionType.DirectConnection,
        )

        translate_worker.request_translation('success')

        self.assertEqual(1, translator.usage_calls)
        self.assertEqual([(True, True)], translator.states)
        self.assertFalse(translate_worker.on_working)
        self.assertFalse(usage_worker.on_working)

        failing_translator = Translator(fail=True)
        translate_worker = EngineWorker(failing_translator)
        usage_worker = EngineWorker(failing_translator)
        translate_worker.complete.connect(
            usage_worker.request_usage,
            Qt.ConnectionType.DirectConnection,
        )

        with patch.object(engine, 'traceback_error',
                          return_value='translation traceback'), \
                patch.object(engine.log, 'error'):
            translate_worker.request_translation('failure')

        self.assertEqual(0, failing_translator.usage_calls)
        self.assertFalse(translate_worker.on_working)
        self.assertFalse(usage_worker.on_working)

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
        engine_class = SimpleNamespace(name='engine')
        translator = Mock(
            placeholder='placeholder', separator='separator', name='engine')
        worker = PreparationWorker(engine_class, Ebook())
        completions = []
        worker.finished.connect(
            lambda cache_id: completions.append(
                (cache_id, worker.on_working)))

        with patch.object(advanced, 'get_element_handler',
                          return_value=element_handler), \
                patch.object(advanced, 'get_translator',
                             return_value=translator), \
                patch.object(advanced, 'build_translation_cache_identity',
                             return_value=SimpleNamespace(value='cache-id')), \
                patch.object(advanced, 'get_cache', return_value=cache), \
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
    def test_active_network_close_defers_in_real_qt_threads(self):
        with materialized_probe_script('qt_active_close_probe.py') as probe_path:
            for dialog_name in ('engine', 'setting'):
                with self.subTest(dialog=dialog_name):
                    result = subprocess.run(
                        [sys.executable, '-e', str(probe_path), '--',
                         dialog_name],
                        cwd=probe_path.parent,
                        capture_output=True,
                        text=True,
                        timeout=10,
                    )
                    output = result.stdout + result.stderr
                    self.assertEqual(0, result.returncode, output)
                    self.assertIn(
                        'active-close-cleanup-ok:%s' % dialog_name,
                        output)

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
            _pending_done_result=None,
            _done_completed=False,
            usage_worker=SimpleNamespace(on_working=False),
            translate_worker=SimpleNamespace(on_working=False),
            usage_thread=RecordingThread('usage', events),
            translation_thread=RecordingThread('translation', events),
        )
        dialog._finalize_done = lambda result: EngineTester._finalize_done(
            dialog, result)

        with patch.object(engine, 'QDialog', RecordingDialog):
            EngineTester.done(dialog, 3)

        self.assertEqual([
            ('usage', 'quit'),
            ('usage', 'wait'),
            ('translation', 'quit'),
            ('translation', 'wait'),
            ('dialog', 'done', 3),
        ], events)

    def test_engine_tester_defers_close_while_network_work_is_active(self):
        events = []
        translate_worker = SimpleNamespace(on_working=True)
        dialog = SimpleNamespace(
            events=events,
            _pending_done_result=None,
            _done_completed=False,
            usage_worker=SimpleNamespace(on_working=False),
            translate_worker=translate_worker,
            usage_thread=RecordingThread('usage', events),
            translation_thread=RecordingThread('translation', events),
        )
        dialog._finalize_done = lambda result: EngineTester._finalize_done(
            dialog, result)

        with patch.object(engine, 'QDialog', RecordingDialog):
            started = time.monotonic()
            EngineTester.done(dialog, 4)
            elapsed = time.monotonic() - started
            EngineTester.done(dialog, 8)

            self.assertLess(elapsed, 0.1)
            self.assertEqual([], events)
            self.assertEqual(4, dialog._pending_done_result)

            translate_worker.on_working = False
            EngineTester._complete_pending_done(dialog)
            EngineTester._complete_pending_done(dialog)

        self.assertEqual([
            ('usage', 'quit'),
            ('usage', 'wait'),
            ('translation', 'quit'),
            ('translation', 'wait'),
            ('dialog', 'done', 4),
        ], events)

    def test_settings_dialog_stops_thread_before_done(self):
        events = []
        dialog = SimpleNamespace(
            events=events,
            _pending_done_result=None,
            _done_completed=False,
            model_worker=SimpleNamespace(on_working=False),
            model_thread=RecordingThread('model', events),
        )
        dialog._finalize_done = lambda result: TranslationSetting._finalize_done(
            dialog, result)

        with patch.object(setting, 'QDialog', RecordingDialog):
            TranslationSetting.done(dialog, 9)

        self.assertEqual([
            ('model', 'quit'),
            ('model', 'wait'),
            ('dialog', 'done', 9),
        ], events)

    def test_settings_dialog_defers_close_while_model_fetch_is_active(self):
        events = []
        model_worker = SimpleNamespace(on_working=True)
        dialog = SimpleNamespace(
            events=events,
            _pending_done_result=None,
            _done_completed=False,
            model_worker=model_worker,
            model_thread=RecordingThread('model', events),
        )
        dialog._finalize_done = lambda result: TranslationSetting._finalize_done(
            dialog, result)

        with patch.object(setting, 'QDialog', RecordingDialog):
            started = time.monotonic()
            TranslationSetting.done(dialog, 6)
            elapsed = time.monotonic() - started
            TranslationSetting.done(dialog, 2)

            self.assertLess(elapsed, 0.1)
            self.assertEqual([], events)
            self.assertEqual(6, dialog._pending_done_result)

            model_worker.on_working = False
            TranslationSetting._complete_pending_done(dialog)
            TranslationSetting._complete_pending_done(dialog)

        self.assertEqual([
            ('model', 'quit'),
            ('model', 'wait'),
            ('dialog', 'done', 6),
        ], events)


class TestQtProbePortability(unittest.TestCase):
    def test_probe_suites_do_not_resolve_scripts_from_current_directory(self):
        probe_cases = (
            (TestDialogThreadOwnership,
             'test_late_constructor_failures_do_not_leave_running_threads'),
            (TestDialogShutdown,
             'test_active_network_close_defers_in_real_qt_threads'),
        )
        for case_class, method_name in probe_cases:
            with self.subTest(method=method_name), TemporaryDirectory() \
                    as unrelated_dir, patch.object(
                        Path, 'cwd', return_value=Path(unrelated_dir)):
                result = unittest.TestResult()
                case_class(method_name).run(result)

            self.assertEqual([], result.failures)
            self.assertEqual([], result.errors)
