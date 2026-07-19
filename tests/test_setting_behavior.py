import unittest

from ..setting import EngineConfigBindings


class FakeSignal:
    def __init__(self):
        self.handlers = []

    def connect(self, handler):
        self.handlers.append(handler)

    def emit(self, value):
        for handler in self.handlers:
            handler(value)


class FakeValueWidget:
    def __init__(self):
        self.valueChanged = FakeSignal()
        self.signals_blocked = False
        self.value = 0

    def blockSignals(self, blocked):
        previous = self.signals_blocked
        self.signals_blocked = blocked
        return previous

    def setValue(self, value):
        self.value = value
        if not self.signals_blocked:
            self.valueChanged.emit(value)


class FakeEngine:
    def __init__(self):
        self.config = {}


class TestEngineSettingBindings(unittest.TestCase):
    def test_switching_engines_keeps_request_settings_isolated(self):
        engine_a = FakeEngine()
        engine_b = FakeEngine()
        current_engine = [engine_a]
        token_limit = FakeValueWidget()
        bindings = EngineConfigBindings(lambda: current_engine[0])
        bindings.connect(token_limit.valueChanged, 'token_limit')

        bindings.set_value(token_limit, 11)
        token_limit.setValue(12)
        current_engine[0] = engine_b
        bindings.set_value(token_limit, 22)
        token_limit.setValue(33)

        self.assertEqual({'token_limit': 12}, engine_a.config)
        self.assertEqual({'token_limit': 33}, engine_b.config)
        self.assertEqual(1, len(token_limit.valueChanged.handlers))
