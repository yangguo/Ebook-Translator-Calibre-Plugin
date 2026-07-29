import re
from dataclasses import dataclass
from collections import Counter


_URL_PATTERN = re.compile(r'https?://[^\s<>()]+')
_NUMBER_PATTERN = re.compile(
    r'(?<![\w_])[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?')
_PLACEHOLDER_PATTERN = re.compile(r'\{\{\s*id\s*_\s*(\d+)\s*\}\}')


@dataclass(frozen=True)
class QualityFinding:
    code: str
    severity: str
    details: dict


class QualityReport:
    def __init__(self, findings=(), translation=''):
        self.findings = tuple(findings)
        self.translation = translation

    @property
    def blocking(self):
        return [item for item in self.findings if item.severity == 'blocking']

    @property
    def warnings(self):
        return [item for item in self.findings if item.severity == 'warning']

    @property
    def needs_review(self):
        return bool(self.findings)

    def to_record(self):
        details = {item.code: item.details for item in self.findings}
        return (
            [item.code for item in self.findings], details,
            'needs_review' if self.needs_review else 'clean')


class TranslationQualityValidator:
    def validate_structural(
            self, source, translation, separator=None,
            placeholder_pattern=None):
        findings = []
        source = source or ''
        translation = translation or ''
        source_tokens = self._placeholders(source)
        translation_tokens = self._placeholders(translation)
        if source_tokens != translation_tokens:
            findings.append(QualityFinding(
                'placeholder_mismatch', 'blocking', {
                    'expected': list(source_tokens.elements()),
                    'actual': list(translation_tokens.elements()),
                }))
        if separator and translation.strip():
            source_count = len(re.split(separator, source.strip()))
            translation_count = len(re.split(separator, translation.strip()))
            if source_count != translation_count:
                findings.append(QualityFinding(
                    'segment_mismatch', 'blocking', {
                        'expected': source_count,
                        'actual': translation_count,
                    }))
        return QualityReport(findings, translation)

    def validate_final(self, source, translation):
        source = source or ''
        translation = translation or ''
        findings = []
        if source.strip() and not translation.strip():
            findings.append(QualityFinding('empty_output', 'blocking', {}))
            return QualityReport(findings, translation)

        source_urls = self._urls(source)
        translation_urls = self._urls(translation)
        if source_urls != translation_urls:
            findings.append(QualityFinding(
                'url_mismatch', 'warning', {
                    'expected': sorted(source_urls.elements()),
                    'actual': sorted(translation_urls.elements()),
                }))

        source_numbers = self._numbers(source)
        translation_numbers = self._numbers(translation)
        if source_numbers != translation_numbers:
            findings.append(QualityFinding(
                'number_mismatch', 'warning', {
                    'expected': sorted(source_numbers.elements()),
                    'actual': sorted(translation_numbers.elements()),
                }))

        if self._normalized(source) == self._normalized(translation):
            findings.append(QualityFinding('unchanged_output', 'warning', {}))

        source_length = len(self._normalized(source))
        translation_length = len(self._normalized(translation))
        if source_length >= 10 and translation_length:
            ratio = translation_length / source_length
            if ratio < 0.15 or ratio > 5:
                findings.append(QualityFinding(
                    'length_outlier', 'warning', {'ratio': round(ratio, 3)}))
        repeated_unit = self._repeated_unit(translation)
        if repeated_unit is not None:
            findings.append(QualityFinding(
                'repetition', 'warning', {'unit': repeated_unit}))
        return QualityReport(findings, translation)

    def _placeholders(self, text):
        return Counter(_PLACEHOLDER_PATTERN.findall(text))

    def _urls(self, text):
        return Counter(match.rstrip('.,;:!?') for match in _URL_PATTERN.findall(text))

    def _numbers(self, text):
        text = _PLACEHOLDER_PATTERN.sub('', text)
        return Counter(_NUMBER_PATTERN.findall(text))

    def _normalized(self, text):
        return re.sub(r'\s+', '', text).casefold()

    def _repeated_unit(self, text):
        normalized = self._normalized(text)
        if len(normalized) < 8:
            return None
        for unit_length in range(1, len(normalized) // 2 + 1):
            if len(normalized) % unit_length:
                continue
            unit = normalized[:unit_length]
            if len(normalized) // unit_length >= 3 \
                    and unit * (len(normalized) // unit_length) == normalized:
                return unit
        return None
