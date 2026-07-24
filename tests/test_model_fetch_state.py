import unittest

from ..setting import ModelFetchState, should_auto_fetch_models


class TestModelFetchState(unittest.TestCase):
    def test_custom_endpoint_does_not_auto_fetch_models(self):
        class Engine:
            endpoint = 'https://api.openai.com/v1/chat/completions'
            config = {
                'endpoint': 'https://api.example.com/v1/chat/completions',
                'model': 'deepseek-v3-2-251201',
            }

        self.assertFalse(should_auto_fetch_models(Engine))

    def test_default_endpoint_can_auto_fetch_models(self):
        class Engine:
            endpoint = 'https://api.openai.com/v1/chat/completions'
            config = {'model': 'gpt-4o'}

        self.assertTrue(should_auto_fetch_models(Engine))

    def test_automatic_failure_does_not_request_dialog(self):
        state = ModelFetchState()
        state.begin(manual=False)

        self.assertFalse(state.finish(success=False))

    def test_manual_failure_requests_dialog(self):
        state = ModelFetchState()
        state.begin(manual=True)

        self.assertTrue(state.finish(success=False))

    def test_completion_resets_manual_request_state(self):
        state = ModelFetchState()
        state.begin(manual=True)
        self.assertFalse(state.finish(success=True))
        state.begin(manual=False)

        self.assertFalse(state.finish(success=False))

    def test_overlapping_fetches_keep_manual_failure_visible(self):
        state = ModelFetchState()
        state.begin(manual=True)
        state.begin(manual=False)

        self.assertTrue(state.finish(success=False))
        self.assertFalse(state.finish(success=False))
