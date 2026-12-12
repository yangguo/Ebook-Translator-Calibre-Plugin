import re
import time
import json
import threading
from random import uniform as _uniform
from time import monotonic as _monotonic
from types import GeneratorType

from calibre.utils.localization import _  # type: ignore

from ..engines import builtin_engines
from ..engines import GoogleFreeTranslateNew
from ..engines.base import Base
from ..engines.base import PromptContext
from ..engines.custom import CustomTranslate

from .utils import log, sep, trim, dummy, traceback_error
from .fingerprint import build_cache_identity, build_translation_profile
from .config import get_config
from .exception import (
    TranslationFailed, TranslationCanceled, TranslationRejected)
from .handler import Handler
from .token_usage import TokenCounter, TokenUsage, token_estimate
from .glossary import Glossary
from .quality import QualityReport, TranslationQualityValidator
from .repair import (
    RepairPolicy, StructuralRepairer, WarningRepairer, strip_repair_markers)


_PROVIDER_SAFETY_SENTINEL = 'user safety: safe'
_RATE_LIMIT_429_PATTERN = re.compile(r'(?<![A-Za-z0-9])429(?![A-Za-z0-9])')
_RETRY_AFTER_HEADER_PATTERN = re.compile(
    r'retry-after\s*:\s*(\d+(?:\.\d+)?)', re.IGNORECASE)
_RETRY_AFTER_TEXT_PATTERN = re.compile(
    r'retry\s+after\s+(\d+(?:\.\d+)?)\s*(ms|milliseconds?|s|sec|seconds?)\b',
    re.IGNORECASE)
_RATE_LIMIT_TERMS = (
    'too many requests', 'rate_limit', 'rate limit', 'resource_exhausted',
    'retry-after', 'overloaded')
_TRANSIENT_GATEWAY_PATTERN = re.compile(
    r'(?<![A-Za-z0-9])(?:500|502|503|504|520|522|524|529)(?![A-Za-z0-9])')
_TRANSIENT_NETWORK_TERMS = (
    'timed out', 'timeout', 'remotedisconnected', 'connectionreseterror',
    'connection reset', 'bad gateway', 'service unavailable',
    'gateway timeout', 'broken pipe', 'eof occurred in violation of protocol',
    'incomplete read', 'incompleteread')


def _is_rate_limit_error(message):
    if not isinstance(message, str) or not message:
        return False
    lowered = message.casefold()
    if 'insufficient_quota' in lowered:
        return False
    return _RATE_LIMIT_429_PATTERN.search(message) is not None or any(
        term in lowered for term in _RATE_LIMIT_TERMS)


def _is_transient_overload_error(message):
    if not isinstance(message, str) or not message:
        return False
    if _is_rate_limit_error(message):
        return True
    lowered = message.casefold()
    return _TRANSIENT_GATEWAY_PATTERN.search(message) is not None or any(
        term in lowered for term in _TRANSIENT_NETWORK_TERMS)


def _parse_retry_after(message):
    if not isinstance(message, str) or not message:
        return None
    header_match = _RETRY_AFTER_HEADER_PATTERN.search(message)
    if header_match is not None:
        return min(60.0, max(1.0, float(header_match.group(1))))
    text_match = _RETRY_AFTER_TEXT_PATTERN.search(message)
    if text_match is not None:
        value = float(text_match.group(1))
        if text_match.group(2).casefold().startswith('ms') \
                or text_match.group(2).casefold().startswith('millisecond'):
            value /= 1000.0
        return min(60.0, max(1.0, value))
    return None


def _compute_retry_delay(retry, current_interval, error_message):
    next_interval = current_interval + 5
    if not _is_rate_limit_error(error_message):
        return next_interval
    backoff = min(60, 10 * (2 ** (retry - 1)))
    retry_after = _parse_retry_after(error_message)
    return max(
        next_interval, backoff,
        int(round(retry_after)) if retry_after is not None else 0)


load_translations()  # type: ignore


class ProgressBar:
    total = 0
    length = 0.0
    step = 0

    _count = 0

    def load(self, total):
        self.total = total
        self.step = 1.0 / total

    @property
    def count(self):
        self._count += 1
        self.length += self.step
        return self._count


class Translation:
    def __init__(self, translator, glossary, fallback_translator=None,
                 refusal_keywords=None, token_limit=0, repair_enabled=True,
                 repair_attempts=2, warning_repair_enabled=True):
        self.translator = translator
        self.glossary = glossary
        self.fallback_translator = fallback_translator
        self.refusal_keywords = [
            keyword.strip().casefold()
            for keyword in (refusal_keywords or []) if keyword.strip()]

        self.fresh = False
        self.batch = False
        self.progress = dummy
        self.log = dummy
        self.streaming = dummy
        self.callback = dummy
        self.cancel_request = dummy
        self.token_usage_callback = dummy

        self.total = 0
        self.progress_bar = ProgressBar()
        self.abort_count = 0
        self._abort_lock = threading.Lock()
        self._active_concurrency = 1
        self._rate_limit_until = 0.0
        token_engines = [translator]
        if fallback_translator is not None:
            token_engines.append(fallback_translator)
        self.token_tracking = any(
            getattr(engine, 'free', False) is not True
            for engine in token_engines)
        self.token_counter = TokenCounter(
            token_limit if self.token_tracking else 0)
        self.quality_validator = TranslationQualityValidator()
        self.repair_enabled = repair_enabled
        self.repairer = StructuralRepairer(
            self.quality_validator, RepairPolicy(repair_attempts))
        self.warning_repair_enabled = warning_repair_enabled
        self.warning_repairer = WarningRepairer(
            self.quality_validator, RepairPolicy(repair_attempts))

    @property
    def token_limit(self):
        return self.token_counter.limit

    @property
    def token_usage(self):
        return self.token_counter.snapshot()

    def set_fresh(self, fresh):
        self.fresh = fresh

    def set_batch(self, batch):
        self.batch = batch

    def set_progress(self, progress):
        self.progress = progress

    def set_logging(self, log):
        self.log = log

    def set_streaming(self, streaming):
        self.streaming = streaming

    def set_callback(self, callback):
        self.callback = callback

    def set_cancel_request(self, cancel_request):
        self.cancel_request = cancel_request

    def set_token_usage_callback(self, callback):
        self.token_usage_callback = callback

    def record_token_usage(self, translator, input_text, output_text=''):
        if getattr(translator, 'free', False) is True:
            return self.token_usage
        consume = getattr(translator, 'consume_token_usage', None)
        usage = consume(output_text) if callable(consume) else None
        if usage is not None:
            try:
                usage = TokenUsage(
                    usage.input_tokens, usage.output_tokens,
                    usage.total_tokens, bool(usage.estimated))
            except (AttributeError, TypeError, ValueError):
                usage = None
        if usage is not None and usage.estimated \
                and usage.input_tokens == 0:
            input_tokens = token_estimate(input_text)
            usage = TokenUsage(
                input_tokens, usage.output_tokens,
                input_tokens + usage.output_tokens, True)
        if usage is None:
            input_tokens = token_estimate(input_text)
            output_tokens = token_estimate(output_text)
            usage = TokenUsage(
                input_tokens, output_tokens,
                input_tokens + output_tokens, True)
        snapshot = self.token_counter.add(usage)
        self.token_usage_callback(snapshot)
        return snapshot

    def need_stop(self):
        # Cancel the request if there are more than max continuous errors.
        try:
            max_error_count = int(self.translator.max_error_count)
        except (TypeError, ValueError):
            return False
        threshold = max_error_count * max(1, self._active_concurrency)
        return max_error_count > 0 and self.abort_count >= threshold

    def _record_rate_limit(self, delay):
        with self._abort_lock:
            self._rate_limit_until = max(
                self._rate_limit_until, _monotonic() + max(0.0, float(delay)))

    def _wait_for_rate_limit(self):
        waited = False
        while True:
            if self.cancel_request() or self.token_usage['reached']:
                raise TranslationCanceled(_('Translation canceled.'))
            with self._abort_lock:
                remaining = self._rate_limit_until - _monotonic()
            if remaining <= 0:
                break
            waited = True
            time.sleep(min(remaining, 1.0))
        if waited and self._active_concurrency > 1:
            if self.cancel_request() or self.token_usage['reached']:
                raise TranslationCanceled(_('Translation canceled.'))
            time.sleep(_uniform(0.2, 1.2))

    def _is_refusal(self, translation):
        if not isinstance(translation, str):
            return False
        content = translation.casefold().strip()
        return any(
            keyword in content for keyword in self.refusal_keywords)

    def _is_provider_safety_sentinel(self, translation):
        return isinstance(translation, str) and \
            translation.casefold().strip() == _PROVIDER_SAFETY_SENTINEL

    def _translate_with(self, translator, text, check_refusal=True,
                        context=None):
        translation = ''
        usage_recorded = False
        try:
            if context is not None and \
                    getattr(translator, 'supports_prompt_context', False) is True:
                result = translator.translate_with_context(text, context)
            else:
                result = translator.translate(text)
            if isinstance(result, GeneratorType):
                chunks = []
                try:
                    for chunk in result:
                        chunks.append(chunk)
                finally:
                    translation = ''.join(chunks)
                    self.record_token_usage(translator, text, translation)
                    usage_recorded = True
            else:
                translation = result
                self.record_token_usage(translator, text, translation)
                usage_recorded = True
            if not translation or not translation.strip():
                raise TranslationRejected(
                    _('The translation engine returned an empty result.'))
            if self._is_provider_safety_sentinel(translation) or \
                    (check_refusal and self._is_refusal(translation)):
                raise TranslationRejected(_(
                    'The translation engine refused to translate the content.'))
            return translation
        except TranslationCanceled:
            raise
        except Exception:
            if not usage_recorded:
                self.record_token_usage(translator, text, translation)
            raise

    def _translate_once(self, text, context=None):
        if self.fallback_translator is None:
            translation = ''
            usage_recorded = False
            try:
                if context is not None and getattr(
                        self.translator, 'supports_prompt_context', False) is True:
                    translation = self.translator.translate_with_context(
                        text, context)
                else:
                    translation = self.translator.translate(text)
                if isinstance(translation, GeneratorType):
                    translation = self._track_stream_usage(
                        translation, self.translator, text,
                        reject_provider_safety_sentinel=True)
                else:
                    self.record_token_usage(
                        self.translator, text, translation)
                    usage_recorded = True
                    if self._is_provider_safety_sentinel(translation):
                        raise TranslationRejected(_(
                            'The translation engine refused to translate the content.'))
                return translation, self.translator
            except TranslationCanceled:
                raise
            except Exception:
                if not usage_recorded:
                    self.record_token_usage(self.translator, text, translation)
                raise

        try:
            return self._translate_with(
                self.translator, text, context=context), self.translator
        except TranslationCanceled:
            raise
        except Exception as primary_error:
            if not self._should_use_fallback(primary_error):
                raise
            if self.token_usage['reached']:
                raise TranslationCanceled(_('Translation canceled.'))
            try:
                translation = self._translate_with(
                    self.fallback_translator, text, check_refusal=False,
                    context=context)
                return translation, self.fallback_translator
            except TranslationCanceled:
                raise
            except Exception as fallback_error:
                raise TranslationFailed(
                    'Primary engine: {}\nFallback engine: {}'.format(
                        primary_error, fallback_error))

    def _should_use_fallback(self, error):
        return isinstance(error, TranslationRejected)

    def _translate_text(self, row, text, retry=0, interval=0, context=None):
        """Translation engine service error code documentation:
        * https://cloud.google.com/apis/design/errors
        * https://www.deepl.com/docs-api/api-access/error-handling/
        * https://platform.openai.com/docs/guides/error-codes/api-errors
        * https://ai.youdao.com/DOCSIRMA/html/trans/api/wbfy/index.html
        * https://api.fanyi.baidu.com/doc/21
        """
        if self.cancel_request() or self.need_stop() \
                or self.token_usage['reached']:
            raise TranslationCanceled(_('Translation canceled.'))
        self._wait_for_rate_limit()
        try:
            translation, translator = self._translate_once(text, context)
            with self._abort_lock:
                self.abort_count = 0
            return translation, translator
        except TranslationCanceled:
            raise
        except Exception as e:
            if self.cancel_request() or self.need_stop() \
                    or self.token_usage['reached']:
                raise TranslationCanceled(_('Translation canceled.'))
            with self._abort_lock:
                self.abort_count += 1
            message = _('Failed to retrieve data from translate engine API.')
            if retry >= self.translator.request_attempt:
                raise TranslationFailed('{}\n{}'.format(message, str(e)))
            retry += 1
            error_text = str(e)
            interval = _compute_retry_delay(retry, interval, error_text)
            # Logging any errors that occur during translation.
            logged_text = text[:200] + '...' if len(text) > 200 else text
            error_messages = [
                sep(), _('Original: {}').format(logged_text), sep('┈'),
                _('Status: Failed {} times / Sleeping for {} seconds')
                .format(retry, interval), sep('┈'), _('Error: {}')
                .format(traceback_error())]
            if row >= 0:
                error_messages.insert(1, _('Row: {}').format(row))
            self.log('\n'.join(error_messages), True)
            if self.translator.match_error(error_text) \
                    and not _is_rate_limit_error(error_text):
                raise TranslationCanceled(_('Translation canceled.'))
            if _is_rate_limit_error(error_text):
                self._record_rate_limit(interval)
            elif _is_transient_overload_error(error_text):
                self._record_rate_limit(min(interval, 5.0))
            time.sleep(interval)
            return self._translate_text(row, text, retry, interval, context)

    def translate_text(self, row, text, retry=0, interval=0):
        translation, _ = self._translate_text(row, text, retry, interval)
        return translation

    def _track_stream_usage(
            self, stream, translator, input_text,
            reject_provider_safety_sentinel=False):
        def tracked():
            chunks = []
            try:
                for chunk in stream:
                    chunks.append(chunk)
                    yield chunk
            finally:
                translation = ''.join(chunks)
                self.record_token_usage(translator, input_text, translation)
            if reject_provider_safety_sentinel and \
                    self._is_provider_safety_sentinel(translation):
                raise TranslationRejected(_(
                    'The translation engine refused to translate the content.'))
        return tracked()

    def translate_paragraph(self, paragraph):
        if self.cancel_request() or self.token_usage['reached']:
            raise TranslationCanceled(_('Translation canceled.'))
        if paragraph.translation and not self.fresh:
            if not self._is_provider_safety_sentinel(paragraph.translation):
                paragraph.is_cache = True
                return
            paragraph.translation = ''
        self.streaming('')
        self.streaming(_('Translating...'))
        glossary_match = None
        suffix = ''
        if isinstance(self.glossary, Glossary):
            glossary_match = self.glossary.prepare(paragraph.original)
            text = glossary_match.content
            suffix = glossary_match.prompt_suffix()
            context = PromptContext(system_suffix=suffix) if suffix else None
        else:
            text = self.glossary.replace(paragraph.original)
            context = None
        translation, translator = self._translate_text(
            paragraph.row, text, context=context)
        # Process streaming text
        if isinstance(translation, GeneratorType):
            if self.total == 1:
                # Only for a single translation.
                temp = ''
                clear = True
                for char in translation:
                    if clear:
                        self.streaming('')
                        clear = False
                    self.streaming(char)
                    time.sleep(0.05)
                    temp += char
            else:
                temp = ''.join([char for char in translation])
            translation = temp
        translation = strip_repair_markers(translation)
        if not isinstance(text, str) or not isinstance(translation, str):
            # Paragraph data is always text in production. This defensive
            # fallback keeps third-party callers with non-text placeholders
            # from crashing before they can supply a real paragraph.
            if glossary_match is not None:
                translation = self.glossary.restore(translation, glossary_match)
            else:
                translation = self.glossary.restore(translation)
            paragraph.translation = translation.strip() \
                if isinstance(translation, str) else translation
            paragraph.quality_flags = []
            paragraph.quality_details = {}
            paragraph.review_state = 'unreviewed'
            paragraph.engine_name = translator.name
            paragraph.target_lang = translator.get_target_lang()
            paragraph.is_cache = False
            return
        merge_enabled = getattr(translator, 'merge_enabled', False) is True
        placeholder = getattr(translator, 'placeholder', Base.placeholder)
        if not isinstance(placeholder, tuple) or len(placeholder) < 2:
            placeholder = Base.placeholder
        structural = self.quality_validator.validate_structural(
            text, translation,
            translator.separator if merge_enabled else None, placeholder[1])
        repair_details = {'repair_attempts': []}
        repaired = False
        if structural.blocking and self.repair_enabled and getattr(
                translator, 'supports_prompt_context', False) is True:
            repair = self.repairer.repair(
                text, translation, structural,
                self._repair_translator(translator),
                separator=translator.separator if merge_enabled else None,
                placeholder_pattern=placeholder[1],
                cancelled=self.cancel_request,
                token_reached=lambda: self.token_usage['reached'],
                system_prefix=suffix)
            translation = repair.translation
            structural = repair.report
            repair_details = repair.details
            repaired = repair.repaired
        raw_translation = translation
        translation = self._restore_glossary(raw_translation, glossary_match)
        paragraph.translation = translation.strip()
        final = self.quality_validator.validate_final(
            paragraph.original, paragraph.translation) \
            if isinstance(paragraph.original, str) else QualityReport()
        warning_repair_details = {'warning_repair_attempts': []}
        warning_repaired = False
        if self.warning_repair_enabled and not structural.blocking \
                and final.warnings and getattr(
                    translator, 'supports_prompt_context', False) is True:
            def validate_warning_candidate(candidate):
                return self._restore_warning_candidate(
                    text, candidate,
                    translator.separator if merge_enabled else None,
                    placeholder[1], glossary_match)

            warning_repair = self.warning_repairer.repair(
                paragraph.original, raw_translation, final,
                self._warning_translator(translator),
                prompt_source=text,
                cancelled=self.cancel_request,
                token_reached=lambda: self.token_usage['reached'],
                validate_candidate=validate_warning_candidate,
                system_prefix=suffix)
            warning_repair_details = warning_repair.details
            if warning_repair.repaired:
                paragraph.translation = warning_repair.translation
                final = warning_repair.report
                warning_repaired = True
        quality = QualityReport(structural.findings + final.findings)
        flags, details, state = quality.to_record()
        details.update(repair_details)
        details.update(warning_repair_details)
        details['repaired'] = repaired or warning_repaired
        paragraph.quality_flags = flags
        paragraph.quality_details = details
        paragraph.review_state = state
        paragraph.engine_name = translator.name
        paragraph.target_lang = translator.get_target_lang()
        paragraph.is_cache = False

    def _restore_glossary(self, content, glossary_match):
        if glossary_match is not None:
            return self.glossary.restore(content, glossary_match)
        return self.glossary.restore(content)

    def _restore_warning_candidate(
            self, source, candidate, separator, placeholder_pattern,
            glossary_match):
        structural = self.quality_validator.validate_structural(
            source, candidate, separator, placeholder_pattern)
        if structural.blocking:
            return None
        return self._restore_glossary(candidate, glossary_match)

    def _repair_translator(self, translator):
        """Run a repair request while respecting shared rate-limit backoff."""
        def translate(content, context):
            self._wait_for_rate_limit()
            try:
                return self._translate_with(
                    translator, content, check_refusal=False, context=context)
            except TranslationCanceled:
                raise
            except Exception as error:
                error_text = str(error)
                if _is_rate_limit_error(error_text):
                    delay = _parse_retry_after(error_text) or 10.0
                    self._record_rate_limit(delay)
                elif _is_transient_overload_error(error_text):
                    delay = _parse_retry_after(error_text) or 5.0
                    self._record_rate_limit(delay)
                raise
        return translate

    def _warning_translator(self, translator):
        """Translate a warning retry before any glossary placeholders restore."""
        return self._repair_translator(translator)

    def process_translation(self, paragraph):
        self.progress(
            self.progress_bar.length, _('Translating: {}/{}').format(
                self.progress_bar.count, self.progress_bar.total))

        self.streaming(paragraph)
        self.callback(paragraph)

        row = paragraph.row
        original = paragraph.original.strip()
        if paragraph.error is None:
            self.log(sep())
            if row >= 0:
                self.log(_('Row: {}').format(row))
            self.log(_('Original: {}').format(original))
            self.log(sep('┈'))
            message = _('Translation: {}')
            if paragraph.is_cache:
                message = _('Translation (Cached): {}')
            self.log(message.format((paragraph.translation or '').strip()))

    def quality_summary(self, paragraphs):
        summary = {
            'clean': 0, 'warning': 0, 'blocking': 0,
            'repaired': 0, 'legacy_imported': 0}
        blocking_codes = {
            'empty_output', 'placeholder_mismatch', 'segment_mismatch'}
        for paragraph in paragraphs:
            raw_flags = getattr(paragraph, 'quality_flags', [])
            flags = set(raw_flags) if isinstance(
                raw_flags, (list, tuple, set)) else set()
            if not flags:
                summary['clean'] += 1
            elif flags & blocking_codes:
                summary['blocking'] += 1
            else:
                summary['warning'] += 1
            details = getattr(paragraph, 'quality_details', {})
            if not isinstance(details, dict):
                details = {}
            if details.get('repaired'):
                summary['repaired'] += 1
            if 'legacy_profile_unknown' in flags:
                summary['legacy_imported'] += 1
        return summary

    def handle(self, paragraphs=[]):
        start_time = time.time()
        char_count = 0
        if self.token_tracking:
            self.token_usage_callback(self.token_usage)
        for paragraph in paragraphs:
            self.total += 1
            char_count += len(paragraph.original)

        self.log(sep())
        self.log(_('Start to translate ebook content'))
        self.log(sep('┈'))
        self.log(_('Item count: {}').format(self.total))
        self.log(_('Character count: {}').format(char_count))

        if self.total < 1:
            raise Exception(_('There is no content need to translate.'))
        self.progress_bar.load(self.total)

        concurrency_limit = 1 if self.token_limit > 0 \
            else self.translator.concurrency_limit
        handler = Handler(
            paragraphs, concurrency_limit,
            self.translate_paragraph, self.process_translation,
            self.translator.request_interval,
            should_stop=lambda: self.token_usage['reached'] or self.need_stop())
        try:
            self._active_concurrency = max(1, int(handler.concurrency_limit))
        except (TypeError, ValueError):
            self._active_concurrency = 1
        handler.handle()

        self.log(sep())
        summary = self.quality_summary(paragraphs)
        self.log(_(
            'Translation quality: clean {clean}, warning {warning}, '
            'blocking {blocking}, repaired {repaired}, legacy imported '
            '{legacy_imported}').format(**summary))
        usage = self.token_usage
        if self.token_tracking:
            approximation = ' ≈' if usage['estimated'] else ''
            self.log(_(
                'Token usage{}: input {}, output {}, total {}').format(
                    approximation, usage['input_tokens'],
                    usage['output_tokens'], usage['total_tokens']))
        if usage['reached'] and handler.stopped_early:
            message = _(
                'Soft token limit reached ({}); translation stopped after '
                'the current request.').format(usage['limit'])
            self.log(message)
            self.progress(1, message)
            return False
        if self.batch and self.need_stop():
            raise Exception(_('Translation failed.'))
        consuming = round((time.time() - start_time) / 60, 2)
        self.log(_('Time consuming: {} minutes').format(consuming))
        self.log(_('Translation completed.'))
        self.progress(1, _('Translation completed.'))
        return True


def get_engine_class(engine_name=None):
    config = get_config()
    engine_name = engine_name or config.get('translate_engine')
    engines: dict[str, type[Base]] = {
        engine.name: engine for engine in builtin_engines
        if engine.name is not None}
    custom_engines = config.get('custom_engines') or {}
    if engine_name in engines:
        engine_class = engines[engine_name]
    elif engine_name in custom_engines:
        # Each configured custom engine needs its own class-level state. This
        # is especially important when primary and fallback engines are both
        # custom definitions.
        engine_class = type(
            'ConfiguredCustomTranslate', (CustomTranslate,), {})
        engine_data = json.loads(custom_engines[engine_name])
        engine_class.set_engine_data(engine_data)
    else:
        engine_class = GoogleFreeTranslateNew
    engine_preferences = config.get('engine_preferences') or {}
    engine_class.set_config(engine_preferences.get(engine_class.name) or {})
    return engine_class


def get_translator(engine_class=None):
    config = get_config()
    engine_class = engine_class or get_engine_class()
    translator = engine_class()
    translator.set_search_paths(config.get('search_paths'))
    if config.get('proxy_enabled'):
        proxy_type: str | None = config.get('proxy_type')
        proxy_setting: dict[str, list] | None = config.get('proxy_setting')
        if proxy_type is not None and proxy_setting is not None:
            # Compatible with old proxy settings stored as a list.
            if isinstance(proxy_setting, list):
                proxy_setting = {'http': proxy_setting}
            host, port = proxy_setting.get(proxy_type) or ['', '']
            translator.set_proxy(proxy_type, host, port)
    translator.set_merge_enabled(config.get('merge_enabled'))
    return translator


def effective_token_limit(*engines):
    limits = []
    for engine in engines:
        if engine is None or getattr(engine, 'free', False) is True:
            continue
        try:
            limit = int(getattr(engine, 'token_limit', 0) or 0)
        except (TypeError, ValueError, OverflowError):
            continue
        if limit > 0:
            limits.append(limit)
    return min(limits) if limits else 0


def get_fallback_translator(translator, config=None):
    config = config or get_config()
    fallback_engine = config.get('fallback_engine')
    if not fallback_engine or fallback_engine == translator.name:
        return None
    fallback_class = get_engine_class(fallback_engine)
    fallback_translator = get_translator(fallback_class)
    fallback_translator.set_source_lang(translator.source_lang)
    fallback_translator.set_target_lang(translator.target_lang)
    return fallback_translator


def build_translation_cache_identity(
        input_path, translator, source_lang, target_lang, merge_length,
        encoding, config=None):
    config = config or get_config()
    fallback_translator = get_fallback_translator(translator, config)
    glossary_path = config.get('glossary_path') \
        if config.get('glossary_enabled') else None
    profile = build_translation_profile(
        translator, fallback_translator, source_lang, target_lang,
        merge_length, encoding, glossary_path,
        config.get('fallback_refusal_keywords') or [],
        config.get('structural_repair_enabled', True),
        config.get('structural_repair_attempts', 2),
        config.get('quality_warning_repair_enabled', True))
    legacy_encoding = '' if encoding.lower() == 'utf-8' else encoding.lower()
    return build_cache_identity(
        input_path, profile,
        [input_path, translator.name, target_lang, str(merge_length),
         legacy_encoding])


def get_translation(translator, log=None):
    config = get_config()
    glossary = Glossary(translator.placeholder)
    if config.get('glossary_enabled'):
        glossary.load_from_file(config.get('glossary_path'))
    fallback_translator = get_fallback_translator(translator, config)
    repair_enabled = config.get('structural_repair_enabled')
    if repair_enabled is None:
        repair_enabled = True
    repair_attempts = config.get('structural_repair_attempts')
    if repair_attempts is None:
        repair_attempts = 2
    warning_repair_enabled = config.get('quality_warning_repair_enabled')
    if warning_repair_enabled is None:
        warning_repair_enabled = True
    translation = Translation(
        translator, glossary, fallback_translator,
        config.get('fallback_refusal_keywords') or [],
        effective_token_limit(translator, fallback_translator),
        repair_enabled, repair_attempts, warning_repair_enabled)
    if config.get('log_translation'):
        translation.set_logging(log)
    return translation
