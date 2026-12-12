import csv
import json
import re
from dataclasses import dataclass
from pathlib import Path


class GlossaryError(ValueError):
    pass


@dataclass(frozen=True)
class GlossaryTerm:
    source: str
    target: str
    mode: str = 'exact'
    variants: tuple = ()
    category: str = ''


@dataclass(frozen=True)
class GlossaryMatch:
    content: str
    terms: tuple
    replacements: tuple

    def prompt_suffix(self):
        terms = []
        seen = set()
        for item in self.terms:
            if item.term.mode == 'exact' or item.term.source in seen:
                continue
            seen.add(item.term.source)
            terms.append('{} -> {}'.format(item.term.source, item.term.target))
        if not terms:
            return ''
        return ' Translate terminology consistently: ' + '; '.join(terms) + '.'


@dataclass(frozen=True)
class _MatchedTerm:
    term: GlossaryTerm
    variant: str


class Glossary:
    """Legacy replacement API plus request-local contextual glossary matches."""
    def __init__(self, placeholder):
        self.placeholder = placeholder
        self.glossary = []
        self.terms = []

    def load_from_file(self, path):
        try:
            self.load(path)
        except Exception:
            return

    def load(self, path):
        path = Path(path)
        with open(str(path), 'r', encoding='utf-8-sig', newline=None) as file:
            text = file.read().strip()
        if path.suffix.lower() == '.tsv':
            self.load_terms(self._parse_tsv(text))
        else:
            self.load_terms(self._parse_legacy(text))

    def load_terms(self, entries):
        terms = []
        claimed = set()
        for source, target, mode, variants, category in entries:
            if mode not in ('exact', 'inflectable', 'preferred'):
                raise GlossaryError('invalid glossary mode: {}'.format(mode))
            if not source:
                raise GlossaryError('glossary source cannot be empty')
            values = (source, *variants)
            for value in values:
                key = value.casefold()
                if key in claimed:
                    raise GlossaryError('duplicate glossary source or variant: {}'.format(value))
                claimed.add(key)
            terms.append(GlossaryTerm(source, target, mode, tuple(variants), category))
        self.terms = terms
        self.glossary = [(item.source, item.target) for item in terms
                         if item.mode == 'exact']
        # Replace longer terms first so a shorter contained term (e.g. "Harry"
        # before "Harry Potter") does not break longer matches in replace().
        self.glossary.sort(key=lambda words: len(words[0]), reverse=True)

    def prepare(self, content):
        found = []
        for term in self.terms:
            for variant in (term.source, *term.variants):
                for match in self._find(variant, content):
                    found.append((match.start(), match.end(), term, variant))
        found.sort(key=lambda item: (item[0], -(item[1] - item[0]),
                                     item[2].source))
        selected = []
        end = -1
        for item in found:
            if item[0] >= end:
                selected.append(item)
                end = item[1]
        matched_terms = tuple(_MatchedTerm(term, variant)
                              for _, _, term, variant in selected)
        replacements = []
        result = []
        cursor = 0
        for start, end, term, _ in selected:
            result.append(content[cursor:start])
            if term.mode == 'exact':
                replacement = self.placeholder[0].format(format(
                    len(replacements), '06'))
                result.append(replacement)
                replacements.append((replacement, term.target))
            else:
                result.append(content[start:end])
            cursor = end
        result.append(content[cursor:])
        return GlossaryMatch(''.join(result), matched_terms, tuple(replacements))

    def replace(self, content):
        # Retain historical behavior for callers that do not use prepare().
        for wid, words in enumerate(self.glossary):
            content = content.replace(
                words[0], self.placeholder[0].format(format(wid, '06')))
        return content

    def restore(self, content, match=None):
        if match is not None:
            for placeholder, target in match.replacements:
                content = content.replace(placeholder, target)
            return content
        for wid, words in enumerate(self.glossary):
            pattern = self.placeholder[1].format(format(wid, '06'))
            content = re.sub(pattern, lambda _: words[1], content)
        return content

    def _parse_legacy(self, text):
        entries = []
        for group in re.split(r'\n{2,}', text.strip()):
            lines = [line for line in group.splitlines() if line.strip()]
            if lines:
                entries.append((lines[0], lines[1] if len(lines) > 1 else lines[0],
                                'exact', [], ''))
        return entries

    def _parse_tsv(self, text):
        rows = list(csv.reader(text.splitlines(), delimiter='\t'))
        header = ['source', 'target', 'mode', 'variants_json', 'category']
        if not rows or rows[0] != header:
            raise GlossaryError('line 1: expected TSV header {}'.format(
                '\t'.join(header)))
        entries = []
        for line_number, row in enumerate(rows[1:], 2):
            if not any(row):
                continue
            if len(row) < len(header):
                row += [''] * (len(header) - len(row))
            if len(row) != len(header):
                raise GlossaryError('line {}: expected five TSV columns'.format(line_number))
            source, target, mode, variants_json, category = row
            if mode not in ('exact', 'inflectable', 'preferred'):
                raise GlossaryError('line {}: invalid mode {}'.format(
                    line_number, mode))
            try:
                variants = [] if not variants_json else json.loads(variants_json)
            except json.JSONDecodeError as error:
                raise GlossaryError('line {}: invalid variants_json'.format(
                    line_number)) from error
            if not isinstance(variants, list) or not all(
                    isinstance(item, str) and item for item in variants):
                raise GlossaryError(
                    'line {}: variants_json must be an array of strings'.format(
                        line_number))
            entries.append((source, target, mode, variants, category))
        return entries

    def _find(self, term, content):
        escaped = re.escape(term)
        if term.isascii() and any(char.isalnum() for char in term):
            return re.finditer(r'(?<!\w){}(?!\w)'.format(escaped), content,
                               flags=re.IGNORECASE)
        return re.finditer(escaped, content)
