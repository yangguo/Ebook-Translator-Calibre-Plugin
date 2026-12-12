import re
from dataclasses import dataclass

from ..engines.base import PromptContext


_REPAIR_RESPONSE = re.compile(
    r'\A\[\[\[TRANSLATION\]\]\]\n?(.*?)\n?\[\[\[/TRANSLATION\]\]\]\Z',
    re.DOTALL)
_REPAIR_OPENING = re.compile(r'\A\[{2,3}TRANSLATION\]{2,3}')
_REPAIR_CLOSING = re.compile(r'\[{2,3}/TRANSLATION\]{2,3}\s*\Z')
_REPAIR_MARKER_LINE = re.compile(
    r'^\s*\[{2,3}/?TRANSLATION\]{2,3}\s*$', re.MULTILINE)
_BARE_REPAIR_WRAPPER = re.compile(r'\A\[\[\[\s*(.*?)\s*\]\]\]\Z', re.DOTALL)
_BEARER_SECRET_PATTERN = re.compile(r'(Bearer\s+)\S+', re.IGNORECASE)
_QUERY_KEY_SECRET_PATTERN = re.compile(
    r'([?&](?:api_?key|key|token)=)[^&\s]+', re.IGNORECASE)
_SPECIFIC_ERROR_PATTERN = re.compile(
    r'(?:HTTP\s+Error\s+\d{3}[^\n]*|Retry-After:\s*\S+|'
    r'(?:timed out|RemoteDisconnected|ConnectionResetError|IncompleteRead|'
    r'No content found in response)[^\n]*)',
    re.IGNORECASE)


def parse_repair_response(response):
    """Return an unambiguous repaired translation, or None."""
    if not isinstance(response, str):
        return None
    match = _REPAIR_RESPONSE.match(response)
    if match is None:
        return None
    translation = match.group(1)
    if '[[[TRANSLATION]]]' in translation \
            or '[[[/TRANSLATION]]]' in translation:
        return None
    return translation


def strip_repair_markers(response):
    if not isinstance(response, str):
        return response
    translation = response.strip()
    while True:
        match = _REPAIR_OPENING.match(translation)
        if match is None:
            break
        translation = translation[match.end():].lstrip()
    while True:
        match = _REPAIR_CLOSING.search(translation)
        if match is None:
            break
        translation = translation[:match.start()].rstrip()
    cleaned = _REPAIR_MARKER_LINE.sub('', translation).strip()
    bare = _BARE_REPAIR_WRAPPER.match(cleaned)
    if bare is not None and '[[[' not in bare.group(1) \
            and ']]]' not in bare.group(1):
        cleaned = bare.group(1).strip()
    return cleaned


def _summarize_repair_error(error):
    text = str(error or '').strip()
    if not text:
        return ''
    text = _BEARER_SECRET_PATTERN.sub(r'\1***', text)
    text = _QUERY_KEY_SECRET_PATTERN.sub(r'\1***', text)
    match = _SPECIFIC_ERROR_PATTERN.search(text)
    if match is not None:
        detail = match.group(0).strip()
    else:
        lines = [
            line.strip() for line in text.splitlines()
            if line.strip() and not line.lstrip().startswith('File ')
            and line.strip() != 'Traceback (most recent call last):']
        detail = lines[-1] if lines else text
    return detail[:120]


@dataclass(frozen=True)
class RepairPolicy:
    attempts: int = 2

    def __post_init__(self):
        object.__setattr__(self, 'attempts', max(0, min(2, int(self.attempts))))


@dataclass(frozen=True)
class RepairResult:
    translation: str
    report: object
    details: dict
    repaired: bool


def _repair_content(source, candidate):
    return 'Source:\n{}\n\nCandidate:\n{}'.format(source, candidate)


class StructuralRepairer:
    def __init__(self, validator, policy=None):
        self.validator = validator
        self.policy = policy or RepairPolicy()

    def repair(self, source, candidate, report, translate, separator=None,
               placeholder_pattern=None, cancelled=None, token_reached=None,
               system_prefix=''):
        """Try to remove *all* structural failures without changing the fallback.

        ``translate`` receives repair content and a request-local PromptContext.
        Any invalid answer remains diagnostic data only; it can never replace the
        original candidate.
        """
        details = {'repair_attempts': []}
        if not report.blocking or self.policy.attempts == 0:
            return RepairResult(candidate, report, details, False)
        cancelled = cancelled or (lambda: False)
        token_reached = token_reached or (lambda: False)
        current = candidate
        for attempt in range(self.policy.attempts):
            if cancelled() or token_reached():
                break
            context = PromptContext(system_suffix=(system_prefix or '') +
                                    self._instruction(
                                        source, current, report, separator))
            try:
                response = translate(self._content(source, current), context)
            except Exception as error:
                entry = {
                    'attempt': attempt + 1,
                    'findings': [item.code for item in report.blocking],
                    'error': type(error).__name__,
                }
                detail = _summarize_repair_error(error)
                if detail:
                    entry['error_detail'] = detail
                details['repair_attempts'].append(entry)
                continue
            repaired = parse_repair_response(response)
            if repaired is None and isinstance(response, str):
                repaired = strip_repair_markers(response)
            if not repaired or not repaired.strip():
                details['repair_attempts'].append({
                    'attempt': attempt + 1,
                    'findings': [item.code for item in report.blocking],
                    'error': 'invalid_response',
                })
                continue
            repaired_report = self.validator.validate_structural(
                source, repaired, separator, placeholder_pattern)
            details['repair_attempts'].append({
                'attempt': attempt + 1,
                'findings': [item.code for item in repaired_report.blocking],
            })
            if not repaired_report.blocking:
                return RepairResult(repaired, repaired_report, details, True)
            current = repaired
            report = repaired_report
        original_report = self.validator.validate_structural(
            source, candidate, separator, placeholder_pattern)
        return RepairResult(candidate, original_report, details, False)

    def _instruction(self, source, candidate, report, separator):
        placeholders = sorted(set(re.findall(r'\{\{\s*id\s*_\s*\d+\s*\}\}',
                                              source)))
        segments = len(re.split(separator, source.strip())) if separator else 1
        return (
            ' Repair the candidate translation. Return exactly one '
            '[[[TRANSLATION]]] block and no explanation. Preserve these '
            'placeholders: {}. Preserve {} segments. Fix: {}.'.format(
                ', '.join(placeholders) or '(none)', segments,
                ', '.join(item.code for item in report.blocking)))

    def _content(self, source, candidate):
        return _repair_content(source, candidate)


class WarningRepairer:
    """Retries objective final-warning findings (URL and number mismatches).

    The retried translation replaces the candidate only when it resolves
    every targeted finding without introducing any new finding; otherwise
    the original candidate is kept as-is.
    """

    target_codes = frozenset({'url_mismatch', 'number_mismatch'})

    def __init__(self, validator, policy=None):
        self.validator = validator
        self.policy = policy or RepairPolicy()

    def repair(self, source, candidate, report, translate,
               prompt_source=None, cancelled=None, token_reached=None,
               validate_candidate=None, system_prefix=''):
        details = {'warning_repair_attempts': [], 'repaired': False}
        codes = {item.code for item in report.warnings}
        targets = codes & self.target_codes
        if not targets or self.policy.attempts == 0:
            return RepairResult(candidate, report, details, False)
        cancelled = cancelled or (lambda: False)
        token_reached = token_reached or (lambda: False)
        prompt_source = source if prompt_source is None else prompt_source
        for attempt in range(self.policy.attempts):
            if cancelled() or token_reached():
                break
            context = PromptContext(
                system_suffix=(system_prefix or '') + self._instruction(targets))
            try:
                response = translate(
                    _repair_content(prompt_source, candidate), context)
            except Exception as error:
                self._record(
                    details, attempt, targets, type(error).__name__,
                    _summarize_repair_error(error))
                continue
            repaired = parse_repair_response(response)
            if repaired is None and isinstance(response, str):
                repaired = strip_repair_markers(response)
            if not repaired or not repaired.strip():
                self._record(details, attempt, targets, 'invalid_response')
                continue
            if validate_candidate is not None:
                repaired = validate_candidate(repaired)
                if not isinstance(repaired, str) or not repaired.strip():
                    self._record(details, attempt, targets, 'invalid_structure')
                    continue
            repaired_report = self.validator.validate_final(source, repaired)
            repaired_warnings = {item.code for item in repaired_report.warnings}
            remaining = repaired_warnings & targets
            self._record(details, attempt, remaining, None)
            if not repaired_report.blocking \
                    and not remaining and repaired_warnings <= codes:
                details['repaired'] = True
                return RepairResult(
                    repaired.strip(), repaired_report, details, True)
        return RepairResult(candidate, report, details, False)

    def _record(self, details, attempt, findings, error, error_detail=None):
        entry = {
            'attempt': attempt + 1,
            'findings': sorted(findings),
        }
        if error is not None:
            entry['error'] = error
        if error_detail:
            entry['error_detail'] = error_detail
        details['warning_repair_attempts'].append(entry)

    def _instruction(self, targets):
        return (
            ' Re-translate the source. Return exactly one '
            '[[[TRANSLATION]]] block and no explanation. Preserve every '
            'URL and every number exactly as written. Fix: {}.'.format(
                ', '.join(sorted(targets))))
