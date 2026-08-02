import re
from dataclasses import dataclass

from ..engines.base import PromptContext


_REPAIR_RESPONSE = re.compile(
    r'\A\[\[\[TRANSLATION\]\]\]\n?(.*?)\n?\[\[\[/TRANSLATION\]\]\]\Z',
    re.DOTALL)
_REPAIR_MARKER_LINE = re.compile(
    r'^\s*\[\[\[/?TRANSLATION\]\]\]\s*$', re.MULTILINE)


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
    opening = '[[[TRANSLATION]]]'
    closing = '[[[/TRANSLATION]]]'
    while translation.startswith(opening):
        translation = translation[len(opening):].lstrip()
    while translation.endswith(closing):
        translation = translation[:-len(closing)].rstrip()
    return _REPAIR_MARKER_LINE.sub('', translation).strip()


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


class StructuralRepairer:
    def __init__(self, validator, policy=None):
        self.validator = validator
        self.policy = policy or RepairPolicy()

    def repair(self, source, candidate, report, translate, separator=None,
               placeholder_pattern=None, cancelled=None, token_reached=None):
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
            context = PromptContext(system_suffix=self._instruction(
                source, current, report, separator))
            try:
                response = translate(self._content(source, current), context)
            except Exception as error:
                details['repair_attempts'].append({
                    'attempt': attempt + 1,
                    'findings': [item.code for item in report.blocking],
                    'error': type(error).__name__,
                })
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
        return 'Source:\n{}\n\nCandidate:\n{}'.format(source, candidate)
