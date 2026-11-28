import inspect
import threading
import time
import unittest
from unittest.mock import Mock

from ...lib.exception import TranslationCanceled
from ...lib.handler import Handler


class TestHandlerStopCondition(unittest.TestCase):
    def test_processes_completed_item_before_stopping_pending_queue(self):
        self.assertIn('should_stop', inspect.signature(Handler).parameters)
        paragraphs = [Mock(name='first'), Mock(name='second')]
        translated = []
        processed = []

        def translate(paragraph):
            translated.append(paragraph)
            paragraph.is_cache = False

        handler = Handler(
            paragraphs, 1, translate, processed.append, 0,
            should_stop=lambda: len(translated) == 1)

        handler.handle()

        self.assertEqual([paragraphs[0]], translated)
        self.assertEqual([paragraphs[0]], processed)
        self.assertTrue(handler.stopped_early)

    def test_reaching_condition_on_last_item_is_not_an_early_stop(self):
        paragraph = Mock(name='only')
        paragraph.is_cache = False
        reached = False

        def translate(_paragraph):
            nonlocal reached
            reached = True

        handler = Handler(
            [paragraph], 1, translate, lambda _: None, 0,
            should_stop=lambda: reached)

        handler.handle()

        self.assertFalse(handler.stopped_early)

    def test_stop_condition_is_checked_before_nonzero_request_interval(self):
        paragraphs = [Mock(name='first'), Mock(name='second')]
        translated = []
        processed = []

        def translate(paragraph):
            translated.append(paragraph)
            paragraph.is_cache = False

        handler = Handler(
            paragraphs, 1, translate, processed.append, 0.5,
            should_stop=lambda: len(translated) == 1)

        started = time.monotonic()
        handler.handle()
        elapsed = time.monotonic() - started

        self.assertLess(elapsed, 0.25)
        self.assertEqual([paragraphs[0]], translated)
        self.assertEqual([paragraphs[0]], processed)
        self.assertTrue(handler.stopped_early)

    def test_exception_stops_pending_items_when_condition_is_reached(self):
        paragraphs = [Mock(name='first'), Mock(name='second')]
        translated = []
        processed = []
        reached = False

        def translate(paragraph):
            nonlocal reached
            translated.append(paragraph)
            reached = True
            raise RuntimeError('stream failed')

        handler = Handler(
            paragraphs, 1, translate, processed.append, 0,
            should_stop=lambda: reached)

        handler.handle()

        self.assertEqual([paragraphs[0]], translated)
        self.assertEqual([paragraphs[0]], processed)
        self.assertTrue(handler.stopped_early)

    def test_zero_concurrency_limit_caps_active_workers_and_paces_requests(self):
        paragraphs = [Mock(name=f'p{i}') for i in range(12)]
        lock = threading.Lock()
        active = 0
        max_active = 0

        def translate(paragraph):
            nonlocal active, max_active
            with lock:
                active += 1
                max_active = max(max_active, active)
            time.sleep(0.02)
            with lock:
                active -= 1
            paragraph.is_cache = False

        handler = Handler(paragraphs, 0, translate, lambda _: None, 0)
        self.assertEqual(Handler.default_concurrency_limit,
                         handler.concurrency_limit)
        handler.handle()

        self.assertLessEqual(max_active, Handler.default_concurrency_limit)
        self.assertGreaterEqual(max_active, 2)

    def test_cancellation_preserves_completed_items_in_done_queue(self):
        paragraphs = [Mock(name='first'), Mock(name='second'),
                      Mock(name='third')]
        processed = []
        first_done = threading.Event()
        process_started = threading.Event()
        allow_process_finish = threading.Event()

        def translate(paragraph):
            paragraph.is_cache = False
            if paragraph is paragraphs[0]:
                first_done.set()
                return
            first_done.wait(timeout=1.0)
            process_started.wait(timeout=1.0)
            raise TranslationCanceled('stop')

        def process(paragraph):
            if paragraph is paragraphs[0]:
                process_started.set()
                allow_process_finish.wait(timeout=1.0)
            processed.append(paragraph)

        # Unblock processing shortly after cancellation starts.
        def unblock():
            time.sleep(0.05)
            allow_process_finish.set()

        threading.Thread(target=unblock, daemon=True).start()
        handler = Handler(paragraphs, 2, translate, process, 0)
        handler.handle()

        self.assertEqual([paragraphs[0]], processed)

    def test_stopped_early_not_cleared_by_later_concurrent_worker(self):
        paragraphs = [Mock(name='p0'), Mock(name='p1'), Mock(name='p2')]
        entered = 0
        both_started = threading.Event()
        allow_second_finish = threading.Event()
        lock = threading.Lock()
        stopped = False

        def translate(paragraph):
            nonlocal entered, stopped
            paragraph.is_cache = False
            with lock:
                entered += 1
                idx = entered
                if entered == 2:
                    both_started.set()
            both_started.wait(timeout=1.0)
            if idx == 1:
                with lock:
                    stopped = True
                return
            allow_second_finish.wait(timeout=1.0)

        def process(_paragraph):
            allow_second_finish.set()

        handler = Handler(
            paragraphs, 2, translate, process, 0,
            should_stop=lambda: stopped)
        handler.handle()

        self.assertTrue(handler.stopped_early)
