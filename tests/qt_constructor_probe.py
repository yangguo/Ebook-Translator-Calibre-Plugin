import gc
import sys
from types import SimpleNamespace
from unittest.mock import patch

from qt.core import QApplication, QComboBox, QWidget  # type: ignore

from calibre_plugins.ebook_translator import advanced, setting
from calibre_plugins.ebook_translator.components import chatgpt, engine


app = QApplication.instance() or QApplication([])
app.is_dark_theme = False
dialog_name = sys.argv[1]


class Parent(QWidget):
    def __init__(self):
        QWidget.__init__(self)
        self.current_db = SimpleNamespace(new_api=SimpleNamespace())
        self.target_lang = QComboBox(self)
        self.target_lang.addItem('Chinese')


class Translator:
    lang_codes = {
        'source': {'English': 'en'},
        'target': {'Chinese': 'zh'},
    }

    def set_source_lang(self, language):
        self.source_lang = language

    def set_target_lang(self, language):
        self.target_lang = language

    def get_usage(self):
        return None


parent = Parent()
expected = 'late constructor failure'

try:
    if dialog_name == 'advanced':
        engine_class = SimpleNamespace(
            name='engine', placeholder='placeholder', separator='separator')
        ebook = SimpleNamespace(
            source_lang='English', target_lang='Chinese')
        plugin = SimpleNamespace(ui_settings={})
        with patch.object(advanced, 'get_config', return_value={}), \
                patch.object(advanced, 'get_engine_class',
                             return_value=engine_class), \
                patch.object(
                    advanced.AdvancedTranslation, 'layout_progress',
                    side_effect=RuntimeError(expected)):
            advanced.AdvancedTranslation(
                plugin, parent, SimpleNamespace(), ebook)
    elif dialog_name == 'batch':
        with patch.object(
                chatgpt.ChatgptBatchTranslationManager, 'layout_create',
                return_value=QWidget()), patch.object(
                chatgpt.ChatgptBatchTranslationManager, 'layout_process',
                return_value=QWidget()), patch.object(
                chatgpt.ChatgptBatchTranslationManager, 'layout_details',
                return_value=QWidget()), patch.object(
                chatgpt.ChatgptBatchTranslationManager, 'layout_information',
                side_effect=RuntimeError(expected)):
            chatgpt.ChatgptBatchTranslationManager(
                SimpleNamespace(), SimpleNamespace(), SimpleNamespace(),
                parent)
    elif dialog_name == 'engine':
        with patch.object(
                engine.EngineTester, 'show',
                side_effect=RuntimeError(expected)):
            engine.EngineTester(parent, Translator())
    elif dialog_name == 'setting':
        with patch.object(setting, 'get_config', return_value={}), \
                patch.object(setting, 'get_engine_class',
                             return_value=SimpleNamespace()), \
                patch.object(
                    setting.TranslationSetting, 'main_layout',
                    side_effect=RuntimeError(expected)):
            setting.TranslationSetting(
                SimpleNamespace(), parent, SimpleNamespace())
    else:
        raise AssertionError('unknown dialog: %s' % dialog_name)
except RuntimeError as error:
    if str(error) != expected:
        raise
else:
    raise AssertionError('late constructor failure was not raised')

del parent
gc.collect()
app.processEvents()
print('constructor-failure-cleanup-ok:%s' % dialog_name)
