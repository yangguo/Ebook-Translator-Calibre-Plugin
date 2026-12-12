import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ..advanced import AdvancedTranslation


class TestAdvancedRetryBehavior(unittest.TestCase):
    @patch('calibre_plugins.ebook_translator.advanced.get_translation')
    @patch('calibre_plugins.ebook_translator.advanced.get_translator')
    def test_quality_translation_uses_configured_engine_instance(
            self, mock_get_translator, mock_get_translation):
        engine_class = object()
        translator = Mock()
        translation = Mock()
        mock_get_translator.return_value = translator
        mock_get_translation.return_value = translation
        dialog = SimpleNamespace(
            current_engine=engine_class,
            ebook=SimpleNamespace(source_lang='English', target_lang='Chinese'))

        result = AdvancedTranslation._get_quality_translation(dialog)

        self.assertIs(translation, result)
        mock_get_translator.assert_called_once_with(engine_class)
        translator.set_source_lang.assert_called_once_with('English')
        translator.set_target_lang.assert_called_once_with('Chinese')
        mock_get_translation.assert_called_once_with(translator)

    def make_dialog(self, token_limit_reached, failures, answer='yes'):
        trans_worker = SimpleNamespace(
            token_limit_reached=token_limit_reached,
            cancel_request=Mock(return_value=False),
            set_canceled=Mock(),
        )
        alert = Mock()
        alert.ask.return_value = answer
        table = Mock()
        table.get_selected_paragraphs.return_value = [object()] * failures
        return SimpleNamespace(
            translate_all=True,
            trans_worker=trans_worker,
            table=table,
            alert=alert,
            translate_all_paragraphs=Mock(),
        )

    def finish_translation(self, dialog):
        self.assertTrue(
            hasattr(AdvancedTranslation, '_handle_translation_finished'),
            'Advanced retry completion must be behavior-testable')
        AdvancedTranslation._handle_translation_finished(dialog)

    def test_token_limit_suppresses_failure_alert_and_requeue(self):
        dialog = self.make_dialog(token_limit_reached=True, failures=2)

        self.finish_translation(dialog)

        dialog.table.get_selected_paragraphs.assert_not_called()
        dialog.alert.ask.assert_not_called()
        dialog.translate_all_paragraphs.assert_not_called()
        dialog.trans_worker.set_canceled.assert_called_once_with(False)
        self.assertFalse(dialog.translate_all)

    def test_normal_failure_alert_requeues_when_user_accepts(self):
        dialog = self.make_dialog(token_limit_reached=False, failures=2)

        self.finish_translation(dialog)

        dialog.table.get_selected_paragraphs.assert_called_once_with(True, True)
        dialog.alert.ask.assert_called_once()
        self.assertIn('2', dialog.alert.ask.call_args.args[0])
        dialog.translate_all_paragraphs.assert_called_once_with()
        dialog.trans_worker.set_canceled.assert_not_called()
        self.assertTrue(dialog.translate_all)

    def test_prepare_run_logs_preserves_errors_only_on_retry_run(self):
        errors_text = Mock()
        errors_text.toPlainText.return_value = 'HTTP 429'
        dialog = SimpleNamespace(
            _is_retry_run=True,
            logging_text=Mock(),
            errors_text=errors_text,
            token_usage_label=Mock(),
        )

        AdvancedTranslation._prepare_run_logs(dialog)

        dialog.logging_text.clear.assert_called_once_with()
        errors_text.clear.assert_not_called()
        errors_text.appendPlainText.assert_called_once()
        self.assertFalse(dialog._is_retry_run)

        AdvancedTranslation._prepare_run_logs(dialog)

        errors_text.clear.assert_called_once_with()
