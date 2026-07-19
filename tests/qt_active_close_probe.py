import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

from qt.core import (  # type: ignore
    QApplication, QComboBox, QCoreApplication, QDialog, QEvent, QObject,
    QThread, QWidget, pyqtSlot)

from calibre_plugins.ebook_translator import setting
from calibre_plugins.ebook_translator.components.engine import EngineTester


app = QApplication.instance() or QApplication([])
app.is_dark_theme = False
dialog_name = sys.argv[1]


def process_until(predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.005)
    return False


class BlockingTranslator:
    lang_codes = {
        'source': {'English': 'en'},
        'target': {'Chinese': 'zh'},
    }

    def __init__(self):
        self.entered = threading.Event()
        self.release = threading.Event()
        self.usage_entered = threading.Event()
        self.usage_release = threading.Event()
        self._usage_lock = threading.Lock()
        self._usage_calls = 0

    def set_source_lang(self, language):
        self.source_lang = language

    def set_target_lang(self, language):
        self.target_lang = language

    def get_usage(self):
        with self._usage_lock:
            self._usage_calls += 1
            usage_call = self._usage_calls
        if usage_call == 2:
            self.usage_entered.set()
            if not self.usage_release.wait(5):
                raise RuntimeError('usage probe timed out')
        return None

    @property
    def usage_calls(self):
        with self._usage_lock:
            return self._usage_calls

    def translate(self, text):
        self.entered.set()
        if not self.release.wait(5):
            raise RuntimeError('translation probe timed out')
        return text


def probe_engine_tester():
    class Parent(QWidget):
        def __init__(self):
            QWidget.__init__(self)
            self.target_lang = QComboBox(self)
            self.target_lang.addItem('Chinese')

    parent = Parent()
    translator = BlockingTranslator()
    dialog = EngineTester(parent, translator)
    usage_thread = dialog.usage_thread
    translation_thread = dialog.translation_thread
    finished = []
    dialog.finished.connect(lambda result: finished.append((
        result,
        dialog.usage_thread.isRunning(),
        dialog.translation_thread.isRunning(),
    )))
    try:
        if not process_until(lambda: not dialog.usage_worker.on_working):
            raise AssertionError('initial usage request did not finish')
        if translator.usage_calls != 1:
            raise AssertionError('unexpected initial usage calls: %r' %
                                 translator.usage_calls)
        dialog.translate_worker.request_translation('probe')
        if not process_until(translator.entered.is_set):
            raise AssertionError('translation request did not start')

        class CloseRequestTarget(QObject):
            def __init__(self, target_dialog):
                QObject.__init__(self)
                self.target_dialog = target_dialog
                self.results = [4, 8]
                self.elapsed = []

            def event(self, event):
                if event.type() != QEvent.Type.User:
                    return QObject.event(self, event)
                result = self.results.pop(0)
                started = time.monotonic()
                self.target_dialog.done(result)
                self.elapsed.append(time.monotonic() - started)
                return True

        close_target = CloseRequestTarget(dialog)
        QCoreApplication.postEvent(close_target, QEvent(QEvent.Type.User))
        QCoreApplication.postEvent(close_target, QEvent(QEvent.Type.User))

        # Let translation complete without draining the GUI queue. The close
        # requests above must stay ahead of success handling posted by the
        # translation thread.
        translator.release.set()
        deadline = time.monotonic() + 5
        while (dialog.translate_worker.on_working and
               time.monotonic() < deadline):
            time.sleep(0.005)
        if dialog.translate_worker.on_working:
            raise AssertionError('translation request did not finish')

        app.processEvents()
        if close_target.elapsed and max(close_target.elapsed) >= 0.1:
            raise AssertionError('active EngineTester close blocked')
        if finished:
            raise AssertionError('EngineTester closed before work completed')
        if not translator.usage_entered.wait(5):
            raise AssertionError('success usage refresh did not start')
        if translator.usage_calls != 2:
            raise AssertionError('success usage refresh did not run once: %r' %
                                 translator.usage_calls)
        if (not dialog.usage_worker.on_working or
                dialog.translate_worker.on_working):
            raise AssertionError('unexpected worker state before usage release')

        translator.usage_release.set()
        if not process_until(lambda: bool(finished)):
            raise AssertionError('EngineTester did not finish deferred close')
        if finished != [(4, False, False)]:
            raise AssertionError('unexpected EngineTester state: %r' % finished)
        if (dialog.usage_worker.on_working or
                dialog.translate_worker.on_working):
            raise AssertionError('worker request counters did not balance')
    finally:
        translator.release.set()
        translator.usage_release.set()
        for thread in (usage_thread, translation_thread):
            if thread.isRunning():
                thread.quit()
                thread.wait()


def probe_translation_setting():
    class BlockingGenAI:
        def __init__(self):
            self.entered = threading.Event()
            self.release = threading.Event()

        def get_models(self):
            self.entered.set()
            if not self.release.wait(5):
                raise RuntimeError('model probe timed out')
            return ['model']

    class SettingsHarness(QDialog):
        @pyqtSlot()
        def _complete_pending_done(self):
            setting.TranslationSetting._complete_pending_done(self)

        def _finalize_done(self, result):
            setting.TranslationSetting._finalize_done(self, result)

    dialog = SettingsHarness()
    dialog._pending_done_result = None
    dialog._done_completed = False
    dialog.model_thread = QThread(dialog)
    dialog.model_worker = setting.ModelWorker()
    dialog.model_worker.moveToThread(dialog.model_thread)
    dialog.model_thread.finished.connect(dialog.model_worker.deleteLater)
    dialog.model_worker.finished.connect(dialog._complete_pending_done)
    finished = []
    dialog.finished.connect(lambda result: finished.append((
        result, dialog.model_thread.isRunning())))
    engine = BlockingGenAI()
    engine_class = SimpleNamespace(models=[])
    dialog.model_thread.start()
    try:
        with patch.object(setting, 'GenAI', BlockingGenAI), \
                patch.object(setting, 'get_translator', return_value=engine):
            dialog.model_worker.request(engine_class)
            if not process_until(engine.entered.is_set):
                raise AssertionError('model request did not start')

            started = time.monotonic()
            setting.TranslationSetting.done(dialog, 6)
            setting.TranslationSetting.done(dialog, 2)
            elapsed = time.monotonic() - started
            if elapsed >= 0.1:
                raise AssertionError('active Settings close blocked')
            if finished:
                raise AssertionError('Settings closed before work completed')

            engine.release.set()
            if not process_until(lambda: bool(finished)):
                raise AssertionError('Settings did not finish deferred close')
            if finished != [(6, False)]:
                raise AssertionError('unexpected Settings state: %r' % finished)
    finally:
        engine.release.set()
        if dialog.model_thread.isRunning():
            dialog.model_thread.quit()
            dialog.model_thread.wait()


if dialog_name == 'engine':
    probe_engine_tester()
elif dialog_name == 'setting':
    probe_translation_setting()
else:
    raise AssertionError('unknown dialog: %s' % dialog_name)

print('active-close-cleanup-ok:%s' % dialog_name)
