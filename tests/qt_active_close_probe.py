import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

from qt.core import (  # type: ignore
    QApplication, QComboBox, QDialog, QThread, QWidget, pyqtSlot)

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

    def set_source_lang(self, language):
        self.source_lang = language

    def set_target_lang(self, language):
        self.target_lang = language

    def get_usage(self):
        return None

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
    finished = []
    dialog.finished.connect(lambda result: finished.append((
        result,
        dialog.usage_thread.isRunning(),
        dialog.translation_thread.isRunning(),
    )))
    try:
        if not process_until(lambda: not dialog.usage_worker.on_working):
            raise AssertionError('initial usage request did not finish')
        dialog.translate_worker.request_translation('probe')
        if not process_until(translator.entered.is_set):
            raise AssertionError('translation request did not start')

        started = time.monotonic()
        dialog.done(4)
        dialog.done(8)
        elapsed = time.monotonic() - started
        if elapsed >= 0.1:
            raise AssertionError('active EngineTester close blocked')
        if finished:
            raise AssertionError('EngineTester closed before work completed')

        translator.release.set()
        if not process_until(lambda: bool(finished)):
            raise AssertionError('EngineTester did not finish deferred close')
        if finished != [(4, False, False)]:
            raise AssertionError('unexpected EngineTester state: %r' % finished)
    finally:
        translator.release.set()
        for thread in (dialog.usage_thread, dialog.translation_thread):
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
