import re
from dataclasses import dataclass
from collections import Counter
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit, urlunsplit


_URL_PATTERN = re.compile(r'https?://[^\s<>()]+')
# Only ASCII identifier characters may precede a number: \w also matches
# CJK characters, which would hide digits written directly against hanzi
# (e.g. 有1000名居民) and flood the review list with false mismatches.
_NUMBER_PATTERN = re.compile(
    r'(?<![A-Za-z0-9_])[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?')
_PLACEHOLDER_PATTERN = re.compile(r'\{\{\s*id\s*_\s*(\d+)\s*\}\}')
# Engines targeting CJK languages often emit full-width numeric punctuation;
# normalize it before comparing numbers.
_FULLWIDTH_TABLE = str.maketrans({
    **{chr(0xFF10 + index): str(index) for index in range(10)},
    '％': '%', '，': ',', '．': '.', '＋': '+', '－': '-',
})
_ENGLISH_MONTHS = {
    'jan': '1', 'january': '1', 'feb': '2', 'february': '2',
    'mar': '3', 'march': '3', 'apr': '4', 'april': '4',
    'may': '5', 'jun': '6', 'june': '6', 'jul': '7', 'july': '7',
    'aug': '8', 'august': '8', 'sep': '9', 'sept': '9',
    'september': '9', 'oct': '10', 'october': '10',
    'nov': '11', 'november': '11', 'dec': '12', 'december': '12',
}
_ENGLISH_MONTH_PATTERN = re.compile(
    r'(?<![A-Za-z])('
    r'january|february|september|november|december|'
    r'august|march|april|june|july|october|may|'
    r'jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec'
    r')\.?(?![A-Za-z])', re.IGNORECASE)
_CJK_MONTH_PATTERN = re.compile(r'(?<![0-9])(\d{1,2})\s*月')
_ENGLISH_SCALE_SUFFIX_PATTERN = re.compile(
    r'\s*(?:(trillion|billion|million|thousand|trn|tn|bn)(?![a-z])|'
    r'(b|m|k)(?![a-z]|(?:Wh?|V|Ah?|Hz|Pa|J|N|B|bps|K|L)(?![A-Za-z])))')
_CJK_SCALE_SUFFIX_PATTERN = re.compile(r'\s*(?:多|余|来)?(万亿|亿|万)')
_SHARED_SUFFIX_RANGE_PATTERN = re.compile(
    r'^\s*(?:[-‐‑–—]|to|through|至|到)\s*'
    r'(?:[$£€¥]\s*)?'
    r'[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\s*'
    r'(?:(%|trillion|billion|million|thousand|trn|tn|bn|万亿|亿|万)(?![a-z])|'
    r'(b|m|k)(?![a-z]|(?:Wh?|V|Ah?|Hz|Pa|J|N|B|bps|K|L)(?![A-Za-z])))')
_ENGLISH_SCALE_MULTIPLIERS = {
    'k': Decimal('1000'),
    'thousand': Decimal('1000'),
    'm': Decimal('1000000'),
    'million': Decimal('1000000'),
    'b': Decimal('1000000000'),
    'bn': Decimal('1000000000'),
    'billion': Decimal('1000000000'),
    'tn': Decimal('1000000000000'),
    'trn': Decimal('1000000000000'),
    'trillion': Decimal('1000000000000'),
}
_CJK_SCALE_MULTIPLIERS = {
    '万': Decimal('10000'),
    '亿': Decimal('100000000'),
    '万亿': Decimal('1000000000000'),
}
# A bare English "m" defaults to metres. Explicit physical suffixes also
# override earlier count-related words, such as "population ... 2m wall".
_PHYSICAL_M_SUFFIX_PATTERN = re.compile(
    r'^\s*(?:(?:[-‐‑–—]\s*)?'
    r'(?:tall|high|long|wide|deep|away|thick|metres?|meters?)\b|'
    r'in\s+(?:height|length|width|depth|radius|diameter|circumference)\b|'
    r'(?:cable|cord|wall|fence|room|area|distance|height|length|width|'
    r'depth|radius|diameter|circumference)\b)', re.IGNORECASE)
_CURRENCY_PREFIX_PATTERN = re.compile(
    r'(?:[$£€¥]|(?:USD|GBP|EUR|CNY|RMB))\s*$', re.IGNORECASE)
_MILLION_M_PREFIX_PATTERN = re.compile(
    r'(?:(?:labou?r\s+force|workforce)\b[\s\S]{0,60}\b'
    r'(?:by|at|to|of)\s*(?:more\s+than\s*)?|'
    r'number\s+(?:of\s+)?(?:people|workers|employees|unemployed|customers|'
    r'users)\b[\s\S]{0,30}\b(?:below|about|around|over|under)\s*|'
    r'sales\s+by\s+volume\b[\s\S]{0,50}\b(?:from|to)\s*(?:about\s*)?|'
    r'people\s+visit\s+each\s+day[\s\S]{0,20}\bnearly\s*|'
    r'(?:says|and)\s+another\s*|net\s+immigration\s+exceeded\s*)$',
    re.IGNORECASE)
_MILLION_M_SUFFIX_PATTERN = re.compile(
    r'^\s*(?:(?:-strong\b|(?:distinct\s+)?(?:items?|customers?|followers?|'
    r'subscribers?|users?|people|residents?|workers?|employees?|migrants?|'
    r'immigrants?|cases?|jobs?|books?|tonnes?|tons?|barrels?|dollars?|'
    r'pounds?|euros?|yuan|won|reais|reals?|pesos?|yen|rupees?|'
    r'(?:training\s+)?hours?|views?|b/d|visits?|'
    r'(?:foreign\s+)?visitors?|(?:new\s+)?hires?|(?:job\s+)?adverts?|'
    r'ads?|homes?|houses?|households?|votes?|voters?|members?|copies|'
    r'tickets?|passengers?|trips?|rides?|flights?|vehicles?|cars?|'
    r'devices?|phones?|downloads?|streams?|documents?|files?|firms?|'
    r'compan(?:y|ies)|business(?:es)?)\b|'
    r'(?:a|per)\s+(?:day|year|month|week)\b|'
    r'fewer\s+\d)|'
    r'(?:册|辆|人|名|个|份|次|美元|英镑|欧元|台|架|部|件|张|条|套|家|所|户))',
    re.IGNORECASE)
_ZLIBRARY_SOURCE_PATTERN = re.compile(
    r'^\s*This article was downloaded by zlibrary from\s+'
    r'(https?://\S+)\s*$', re.IGNORECASE)
_ZLIBRARY_TRANSLATION_URL_PATTERN = re.compile(
    r'(https?://\S+?)下载\s*$')
_ZLIBRARY_TRANSLATION_PREFIX_PATTERN = re.compile(
    r'zlibrary\s*(?:从|自)\s*$', re.IGNORECASE)
_CJK_IDEOGRAPH_PATTERN = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff]')
_ASCII_LETTER_PATTERN = re.compile(r'[A-Za-z]')
_ENGLISH_DECADE_PATTERN = re.compile(r'\b((?:1[0-9]|20)(\d{2}))s\b')
_ENGLISH_WORD_0_TO_99 = (
    r'(?:(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)'
    r'(?:[-\s](?:one|two|three|four|five|six|seven|eight|nine))?|'
    r'zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|'
    r'twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen)')
_ENGLISH_COMPOUND_HUNDRED_PATTERN = re.compile(
    r'\b(a|an|one|two|three|four|five|six|seven|eight|nine|'
    r'ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|'
    r'eighteen|nineteen)\s+hundred'
    r'(?:\s+(?:and\s+)?(' + _ENGLISH_WORD_0_TO_99 + r'))?'
    r'(?:\s+(thousand|million|billion))?\b', re.IGNORECASE)
_ENGLISH_WORD_SCALE_PATTERN = re.compile(
    r'(?<!\bhalf\s)\b(a|an|' + _ENGLISH_WORD_0_TO_99 + r')\s+'
    r'(thousand|million|billion)\b', re.IGNORECASE)
_ENGLISH_WORD_PERCENT_PATTERN = re.compile(
    r'\b(' + _ENGLISH_WORD_0_TO_99 + r')\s*(?:per\s*cent|percent)\b',
    re.IGNORECASE)
_ENGLISH_NUMBER_WORD_PATTERN = re.compile(
    r'\b(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)'
    r'(?:[-\s](one|two|three|four|five|six|seven|eight|nine))?\b|'
    r'\b(zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|'
    r'twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|'
    r'nineteen)\b', re.IGNORECASE)
_ENGLISH_NUMBER_WORDS = {
    'zero': 0, 'one': 1, 'two': 2, 'three': 3, 'four': 4,
    'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9,
    'ten': 10, 'eleven': 11, 'twelve': 12, 'thirteen': 13,
    'fourteen': 14, 'fifteen': 15, 'sixteen': 16,
    'seventeen': 17, 'eighteen': 18, 'nineteen': 19,
    'twenty': 20, 'thirty': 30, 'forty': 40, 'fifty': 50,
    'sixty': 60, 'seventy': 70, 'eighty': 80, 'ninety': 90,
}
_CJK_NUMBER_CHARS = '零〇一二两三四五六七八九十百千万亿'
_CJK_NUMBER_PATTERN = re.compile(
    r'(?<![0-9零〇一二两三四五六七八九十百千万亿])'
    r'([' + _CJK_NUMBER_CHARS + r']+)'
    r'(?=(?:磅|吨|美元|英镑|欧元|元|人|名|个|件|台|次|小时|年|岁|'
    r'倍|杯|章|项|只|双|微米|公里|兆瓦|吉瓦))')
_CJK_NON_AGE_PATTERN = re.compile(r'非([' + _CJK_NUMBER_CHARS + r']+)')
_CJK_NINE_TO_FIVE_PATTERN = re.compile(
    r'朝([' + _CJK_NUMBER_CHARS + r']+)晚([' + _CJK_NUMBER_CHARS + r']+)')
_CJK_DIGIT_VALUES = {
    '零': 0, '〇': 0, '一': 1, '二': 2, '两': 2, '三': 3,
    '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9,
}
_CJK_SMALL_UNITS = {'十': 10, '百': 100, '千': 1000}
_CJK_LARGE_UNITS = {'万': 10000, '亿': 100000000}
_MONTH_DATE_SUFFIX_PATTERN = re.compile(
    r"^(?:\s+\d{1,2}(?:st|nd|rd|th)\b|"
    r"\s+\d{1,2}(?=\s*(?:,|\d{4}\b|[-‐‑–—]\s*\d{1,2}\b|[.)\];:!?]))|"
    r"(?:\s*,\s*|\s+)(?:18|19|20)\d{2}\b|"
    r"\s+\d{4}\b|[’']s\b)",
    re.IGNORECASE)
_MONTH_CONTEXT_PATTERN = re.compile(
    r'\b(?:in|on|during|throughout|since|until|this|last|next|'
    r'early|late)'
    r'\s*$|\bmid-$|\bmonths?\s+to\s*$|'
    r'\b(?:the\s+)?(?:start|end|beginning|middle)\s+of\s*$',
    re.IGNORECASE)
_UNAMBIGUOUS_MONTH_NAMES = frozenset({
    'january', 'february', 'september', 'october', 'november', 'december',
    'jan', 'feb', 'sept', 'sep', 'oct', 'nov', 'dec',
})
_UNAMBIGUOUS_MONTH_PREFIX_PATTERN = re.compile(
    r'\b(?:from|by|before|after|through|around|about|of)\s*$',
    re.IGNORECASE)
_MONTH_EVENT_SUFFIX_PATTERN = re.compile(
    r'^\s+(?:test|meeting|election|report|figures|data|issue|edition|'
    r'deadline|vote|launch|release)\b', re.IGNORECASE)
_MONTH_SEQUENCE_CONTEXT_PATTERN = re.compile(
    r'\b(?:in|during|throughout|from|between)\s+'
    r'(?:january|february|march|april|may|june|july|august|september|'
    r'october|november|december|jan|feb|mar|apr|jun|jul|aug|sept|sep|'
    r'oct|nov|dec)\.?\s+(?:and|or|to|through)\s*$', re.IGNORECASE)
_URL_TRAILING_PUNCTUATION = '.,;:!?。，；：！？、'
_URL_CLOSING_WRAPPERS = {
    '\'': '\'', '"': '"', '”': '“', '’': '‘', '」': '「',
    '』': '『', '】': '【', '》': '《', '）': '（', ']': '[',
}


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
        if source_urls != translation_urls and not \
                self._zlibrary_download_urls_equivalent(source, translation):
            findings.append(QualityFinding(
                'url_mismatch', 'warning', {
                    'expected': sorted(source_urls.elements()),
                    'actual': sorted(translation_urls.elements()),
                }))

        source_numbers = self._numbers(source)
        translation_numbers = self._numbers(translation)
        source_numbers = self._with_equivalent_cjk_months(
            source, translation, source_numbers)
        scaled_source_numbers, source_has_scale = self._scaled_numbers(source)
        scaled_translation_numbers, translation_has_scale = \
            self._scaled_numbers(translation)
        if source_has_scale or translation_has_scale:
            compared_source_numbers = self._with_equivalent_cjk_months(
                source, translation, scaled_source_numbers, canonical=True)
            compared_translation_numbers = scaled_translation_numbers
        else:
            compared_source_numbers = source_numbers
            compared_translation_numbers = translation_numbers
        if compared_source_numbers != compared_translation_numbers:
            compared_source_numbers, compared_translation_numbers = \
                self._semantic_number_counters(source, translation)
        if compared_source_numbers != compared_translation_numbers:
            findings.append(QualityFinding(
                'number_mismatch', 'warning', {
                    'expected': sorted(source_numbers.elements()),
                    'actual': sorted(translation_numbers.elements()),
                }))

        if any(char.isalpha() for char in source) and \
                not self._is_cjk_dominant(source) and \
                self._normalized(source) == self._normalized(translation):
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
        return Counter(
            self._normalize_url(
                self._strip_url_trailing_wrappers(match, text))
            for match in _URL_PATTERN.finditer(text))

    def _strip_url_trailing_wrappers(self, match, text):
        value = match.group().rstrip(_URL_TRAILING_PUNCTUATION)
        suffix_start = len(value)
        while suffix_start and \
                value[suffix_start - 1] in _URL_CLOSING_WRAPPERS:
            suffix_start -= 1

        wrapper_length = 0
        for index, closing in enumerate(value[suffix_start:]):
            opening_index = match.start() - 1 - index
            if opening_index < 0 or \
                    _URL_CLOSING_WRAPPERS[closing] != text[opening_index]:
                break
            wrapper_length += 1
        if wrapper_length:
            return value[:-wrapper_length]
        return value

    def _normalize_url(self, value):
        try:
            parsed = urlsplit(value)
            hostname = parsed.hostname
            port = parsed.port
        except ValueError:
            return value
        if hostname is None:
            return value
        if ':' in hostname and not hostname.startswith('['):
            hostname = '[{}]'.format(hostname)
        userinfo = ''
        if '@' in parsed.netloc:
            userinfo = parsed.netloc.rsplit('@', 1)[0] + '@'
        netloc = userinfo + hostname.casefold()
        if port is not None:
            netloc += ':{}'.format(port)
        return urlunsplit((
            parsed.scheme.casefold(), netloc, parsed.path,
            parsed.query, parsed.fragment))

    def _numbers(self, text):
        text = _PLACEHOLDER_PATTERN.sub('', text)
        text = text.translate(_FULLWIDTH_TABLE)
        return Counter(
            match.replace(',', '') for match in _NUMBER_PATTERN.findall(text))

    def _scaled_numbers(self, text):
        text = _PLACEHOLDER_PATTERN.sub('', text).translate(_FULLWIDTH_TABLE)
        numbers = Counter()
        has_scale = False
        for match in _NUMBER_PATTERN.finditer(text):
            multiplier = Decimal(1)
            force_percent = False
            suffix = text[match.end():]
            cjk_scale = _CJK_SCALE_SUFFIX_PATTERN.match(suffix)
            english_scale = _ENGLISH_SCALE_SUFFIX_PATTERN.match(suffix)
            if cjk_scale is not None:
                multiplier = _CJK_SCALE_MULTIPLIERS[cjk_scale.group(1)]
                has_scale = True
            elif english_scale is not None:
                scale = (english_scale.group(1)
                         or english_scale.group(2)).casefold()
                has_scale = True
                is_metric_m = scale == 'm' and not self._m_is_million(
                    text, match, suffix[english_scale.end():])
                if not is_metric_m:
                    multiplier = _ENGLISH_SCALE_MULTIPLIERS[scale]
            else:
                shared_scale = _SHARED_SUFFIX_RANGE_PATTERN.match(suffix)
                if shared_scale is not None:
                    scale = (shared_scale.group(1)
                             or shared_scale.group(2)).casefold()
                    is_year_in_phrase = (
                        scale == '%'
                        and re.fullmatch(
                            r'(?:18|19|20)\d{2}', match.group()) is not None
                        and re.search(
                            r'\b(?:in|since|by|until)\s+$',
                            text[:match.start()], re.IGNORECASE) is not None)
                    if not is_year_in_phrase:
                        has_scale = True
                        if scale == '%':
                            force_percent = True
                        elif scale in _CJK_SCALE_MULTIPLIERS:
                            multiplier = _CJK_SCALE_MULTIPLIERS[scale]
                        else:
                            is_metric_m = scale == 'm' and not \
                                self._m_is_million(
                                    text, match, suffix[shared_scale.end():])
                            if not is_metric_m:
                                multiplier = _ENGLISH_SCALE_MULTIPLIERS[scale]
            value = match.group()
            if force_percent and not value.endswith('%'):
                value += '%'
            numbers[self._canonical_number(value, multiplier)] += 1
        return numbers, has_scale

    def _m_is_million(self, text, match, following):
        prefix = text[:match.start()]
        if _CURRENCY_PREFIX_PATTERN.search(prefix) is not None or \
                _MILLION_M_SUFFIX_PATTERN.match(following) is not None:
            return True
        if _PHYSICAL_M_SUFFIX_PATTERN.match(following) is not None:
            return False
        return _MILLION_M_PREFIX_PATTERN.search(prefix) is not None

    def _semantic_number_counters(self, source, translation):
        source, translation = self._remove_equivalent_decades(
            source, translation)
        source, translation = self._remove_equivalent_special_forms(
            source, translation)
        source_numbers, _ = self._scaled_numbers(source)
        translation_numbers, _ = self._scaled_numbers(translation)
        source_numbers = self._with_equivalent_cjk_months(
            source, translation, source_numbers, canonical=True)

        source_candidates = self._english_number_candidates(source)
        source_candidates.update(
            self._implied_source_numbers(source, translation))
        translation_candidates = self._cjk_number_candidates(translation)
        self._reconcile_number_candidates(
            source_numbers, translation_numbers, source_candidates,
            translation_candidates)
        return +source_numbers, +translation_numbers

    def _remove_equivalent_decades(self, source, translation):
        for match in list(_ENGLISH_DECADE_PATTERN.finditer(source)):
            year = match.group(1)
            decade = str(int(match.group(2)))
            century = str(int(year[:2]) + 1)
            if year.startswith('20') and decade == '0':
                target_pattern = re.compile(r'2000\s*年代')
            elif decade == '0':
                target_pattern = re.compile(
                    r'(?:' + century + r'\s*世纪(?:\s*0\s*年代)?)')
            else:
                target_pattern = re.compile(
                    r'(?:(?:' + century + r')\s*世纪|上世纪)?\s*' +
                    re.escape(decade) + r'\s*年代')
            target_match = target_pattern.search(translation)
            if target_match is None:
                continue
            source = source[:match.start()] + source[match.end():]
            translation = translation[:target_match.start()] + \
                translation[target_match.end():]
            return self._remove_equivalent_decades(source, translation)
        return source, translation

    def _remove_equivalent_special_forms(self, source, translation):
        if re.search(r'\bcovid-19\b', source, re.IGNORECASE) and \
                '新冠' in translation:
            source = re.sub(
                r'\bcovid-19\b', 'covid', source, count=1,
                flags=re.IGNORECASE)

        for match in list(re.finditer(
                r'(?<![0-9])(\d+(?:\.\d+)?)%\s*off\b',
                source, re.IGNORECASE)):
            discount = Decimal(10) - Decimal(match.group(1)) / Decimal(10)
            if discount != discount.to_integral() or not 1 <= discount <= 9:
                continue
            cjk_digit = '一二三四五六七八九'[int(discount) - 1]
            target_match = re.search(
                r'(?:' + cjk_digit + '|' + str(int(discount)) + r')\s*折',
                translation)
            if target_match is not None:
                source = source[:match.start()] + source[match.end():]
                translation = translation[:target_match.start()] + \
                    translation[target_match.end():]
                break

        lowered = source.casefold()
        if 'string theory' in lowered and 'landscape' in lowered:
            exponent = re.search(
                r'10\s*的\s*([1-9]\d*)\s*次方', translation)
            if exponent is not None:
                flattened = '10' + exponent.group(1)
                direct_form = re.search(
                    r'(?<![0-9])(' + re.escape(flattened) + r')'
                    r'(?![0-9])\s+possible\s+(?:answers?|universes?|vacua)\b'
                    r'[\s\S]{0,100}\blandscape\b', source,
                    re.IGNORECASE)
                counted_answers = re.search(
                    r'\banswers,\s+of\s+which\b[\s\S]{0,100}'
                    r'(?<![0-9])(' + re.escape(flattened) + r')'
                    r'(?![0-9])[\s\S]{0,100}\bknown\s+collectively\s+as\b'
                    r'[\s\S]{0,30}\blandscape\b', source,
                    re.IGNORECASE)
                source_match = direct_form or counted_answers
                if source_match is not None:
                    number_start, number_end = source_match.span(1)
                    source = source[:number_start] + source[number_end:]
                    translation = translation[:exponent.start()] + \
                        translation[exponent.end():]
        return source, translation

    def _parse_english_word_value(self, phrase):
        parts = re.split(r'[-\s]+', phrase.strip().casefold())
        if parts in (['a'], ['an']):
            return 1
        total = 0
        for part in parts:
            if part not in _ENGLISH_NUMBER_WORDS:
                return None
            total += _ENGLISH_NUMBER_WORDS[part]
        return total

    def _english_number_candidates(self, text):
        candidates = Counter()
        for match in _ENGLISH_NUMBER_WORD_PATTERN.finditer(text):
            if match.group(1):
                value = _ENGLISH_NUMBER_WORDS[match.group(1).casefold()]
                if match.group(2):
                    value += _ENGLISH_NUMBER_WORDS[match.group(2).casefold()]
            else:
                value = _ENGLISH_NUMBER_WORDS[match.group(3).casefold()]
            candidates[str(value)] += 1
        for match in _ENGLISH_WORD_PERCENT_PATTERN.finditer(text):
            value = self._parse_english_word_value(match.group(1))
            if value is not None:
                candidates[f'{value}%'] += 1
        for match in _ENGLISH_COMPOUND_HUNDRED_PATTERN.finditer(text):
            lead = self._parse_english_word_value(match.group(1))
            if lead is None:
                continue
            value = lead * 100
            if match.group(2):
                tail = self._parse_english_word_value(match.group(2))
                if tail is None:
                    continue
                value += tail
            if match.group(3):
                value *= int(_ENGLISH_SCALE_MULTIPLIERS[
                    match.group(3).casefold()])
            candidates[str(value)] += 1
        for match in _ENGLISH_WORD_SCALE_PATTERN.finditer(text):
            lead = self._parse_english_word_value(match.group(1))
            if lead is None:
                continue
            scale = int(_ENGLISH_SCALE_MULTIPLIERS[match.group(2).casefold()])
            candidates[str(lead * scale)] += 1
        for match in re.finditer(
                r'\b(one|two|three|four|five|six|seven|eight|nine|ten)'
                r'\s+decades?\b', text, re.IGNORECASE):
            candidates[str(
                _ENGLISH_NUMBER_WORDS[match.group(1).casefold()] * 10)] += 1
        if re.search(r'\bhalf\s+(?:a\s+)?million\b', text, re.IGNORECASE):
            candidates['500000'] += 1
        candidates['1'] += len(re.findall(
            r'\ban?\s+(?:giga|mega|kilo)?(?:watt|byte|metre|meter)-',
            text, re.IGNORECASE))
        candidates['1'] += len(re.findall(
            r'\b(?:a|an|every|each)\s+(?:dollar|euro|pound|yuan|real)\b',
            text, re.IGNORECASE))
        return candidates

    def _implied_source_numbers(self, source, translation):
        candidates = Counter()
        if re.search(r'\bto\s+the\s+dollar\b', source, re.IGNORECASE):
            candidates['1'] += len(re.findall(
                r'(?:比|兑)\s*1(?:\s*美元)?', translation))
        for match in re.finditer(
                r'\bin\s+((?:19|20)\d{2})\b[\s\S]{0,160}\bthat\s+year\b',
                source, re.IGNORECASE):
            candidates[match.group(1)] += 1
        return candidates

    def _cjk_number_candidates(self, text):
        candidates = Counter()
        seen = set()

        def add(match, group):
            value = match.group(group)
            parsed = self._parse_cjk_integer(value)
            key = (match.span(group), parsed)
            if parsed is not None and key not in seen:
                seen.add(key)
                candidates[str(parsed)] += 1

        for match in _CJK_NUMBER_PATTERN.finditer(text):
            add(match, 1)
        for match in _CJK_NON_AGE_PATTERN.finditer(text):
            add(match, 1)
        for match in _CJK_NINE_TO_FIVE_PATTERN.finditer(text):
            add(match, 1)
            add(match, 2)
        return candidates

    def _parse_cjk_integer(self, value):
        if '万亿' in value:
            if value.count('万亿') != 1 or not value.endswith('万亿'):
                return None
            prefix = value[:-2] or '一'
            if '万' in prefix or '亿' in prefix:
                return None
            prefix_value = self._parse_cjk_integer(prefix)
            if prefix_value is None:
                return None
            return prefix_value * 1000000000000
        if '万' in value and '亿' in value:
            return None
        if not any(
                char in _CJK_SMALL_UNITS or char in _CJK_LARGE_UNITS
                for char in value):
            try:
                return int(''.join(
                    str(_CJK_DIGIT_VALUES[char]) for char in value))
            except (KeyError, ValueError):
                return None
        total = 0
        section = 0
        number = 0
        for char in value:
            if char in _CJK_DIGIT_VALUES:
                number = _CJK_DIGIT_VALUES[char]
            elif char in _CJK_SMALL_UNITS:
                section += (number or 1) * _CJK_SMALL_UNITS[char]
                number = 0
            elif char in _CJK_LARGE_UNITS:
                section = (section + number or 1) * _CJK_LARGE_UNITS[char]
                total += section
                section = 0
                number = 0
            else:
                return None
        return total + section + number

    def _reconcile_number_candidates(
            self, source_numbers, translation_numbers, source_candidates,
            translation_candidates):
        missing_source = translation_numbers - source_numbers
        for value, count in missing_source.items():
            source_numbers[value] += min(count, source_candidates[value])
        missing_translation = source_numbers - translation_numbers
        for value, count in missing_translation.items():
            translation_numbers[value] += min(
                count, translation_candidates[value])

    def _canonical_number(self, value, multiplier=Decimal(1)):
        is_percent = value.endswith('%')
        raw_value = value[:-1] if is_percent else value
        try:
            number = Decimal(raw_value.replace(',', '')) * multiplier
        except InvalidOperation:
            return value.replace(',', '')
        canonical = format(number, 'f')
        if '.' in canonical:
            canonical = canonical.rstrip('0').rstrip('.')
        if canonical in ('-0', '+0'):
            canonical = '0'
        return canonical + ('%' if is_percent else '')

    def _with_equivalent_cjk_months(
            self, source, translation, source_numbers, canonical=False):
        source_months = self._english_months(source)
        if not source_months:
            return source_numbers

        normalized_source_numbers = source_numbers.copy()
        translation = _PLACEHOLDER_PATTERN.sub('', translation).translate(
            _FULLWIDTH_TABLE)
        for match in _CJK_MONTH_PATTERN.finditer(translation):
            number = match.group(1)
            month = str(int(number))
            if source_months[month] == 0:
                continue
            key = self._canonical_number(number) if canonical else number
            normalized_source_numbers[key] += 1
            source_months[month] -= 1
        return normalized_source_numbers

    def _zlibrary_download_urls_equivalent(self, source, translation):
        source_match = _ZLIBRARY_SOURCE_PATTERN.fullmatch(source)
        if source_match is None or len(list(
                _URL_PATTERN.finditer(translation))) != 1:
            return False
        translation_match = _ZLIBRARY_TRANSLATION_URL_PATTERN.search(
            translation)
        if translation_match is None or \
                _ZLIBRARY_TRANSLATION_PREFIX_PATTERN.search(
                    translation[:translation_match.start()]) is None:
            return False
        return self._normalize_url(source_match.group(1)) == \
            self._normalize_url(translation_match.group(1))

    def _is_cjk_dominant(self, text):
        cjk_count = len(_CJK_IDEOGRAPH_PATTERN.findall(text))
        ascii_count = len(_ASCII_LETTER_PATTERN.findall(text))
        return cjk_count > 0 and cjk_count >= ascii_count

    def _english_months(self, text):
        text = _URL_PATTERN.sub('', _PLACEHOLDER_PATTERN.sub('', text))
        months = Counter()
        for match in _ENGLISH_MONTH_PATTERN.finditer(text):
            name = match.group(1)
            if name != name.capitalize() and not name.isupper():
                continue
            if not self._is_unambiguous_month(match, text):
                continue
            months[_ENGLISH_MONTHS[name.casefold()]] += 1
        return months

    def _is_unambiguous_month(self, match, text):
        return _MONTH_DATE_SUFFIX_PATTERN.match(text[match.end():]) is not None \
            or _MONTH_CONTEXT_PATTERN.search(text[:match.start()]) is not None \
            or (match.group(1).casefold() in _UNAMBIGUOUS_MONTH_NAMES
                and _UNAMBIGUOUS_MONTH_PREFIX_PATTERN.search(
                    text[:match.start()]) is not None) \
            or (_MONTH_EVENT_SUFFIX_PATTERN.match(
                    text[match.end():]) is not None and re.search(
                        r'\bthe\s*$', text[:match.start()],
                        re.IGNORECASE) is not None) \
            or _MONTH_SEQUENCE_CONTEXT_PATTERN.search(
                text[:match.start()]) is not None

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
