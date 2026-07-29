import tempfile
import unittest
from pathlib import Path

from ...engines.base import Base
from ...lib.glossary import Glossary, GlossaryError


class TestContextualGlossary(unittest.TestCase):
    def write(self, name, text):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / name
        path.write_text(text, encoding='utf-8')
        return path

    def test_tsv_parses_modes_variants_and_bom(self):
        path = self.write('terms.tsv', '\ufeffsource\ttarget\tmode\tvariants_json\tcategory\r\n'
                          'colour\t颜色\tinflectable\t["colours"]\tstyle\r\n'
                          'API\t接口\tpreferred\t\ttech\r\n')

        glossary = Glossary(Base.placeholder)
        glossary.load(path)
        match = glossary.prepare('The colours API is public.')

        self.assertEqual(['colour', 'API'], [item.term.source for item in match.terms])
        self.assertEqual('The colours API is public.', match.content)
        self.assertIn('Translate terminology consistently:', match.prompt_suffix())
        self.assertIn('colour -> 颜色', match.prompt_suffix())

    def test_exact_replaces_longest_current_match_and_restores(self):
        path = self.write('terms.tsv', 'source\ttarget\tmode\tvariants_json\tcategory\n'
                          'New York\t纽约\texact\t[]\t\n'
                          'York\t约克\texact\t[]\t\n')
        glossary = Glossary(Base.placeholder)
        glossary.load(path)

        match = glossary.prepare('New York and York')

        self.assertEqual('{{id_000000}} and {{id_000001}}', match.content)
        self.assertEqual('纽约 and 约克', glossary.restore(match.content, match))

    def test_latin_boundary_and_cjk_matching(self):
        glossary = Glossary(Base.placeholder)
        glossary.load_terms([
            ('cat', '猫', 'exact', [], ''),
            ('人工智能', 'AI', 'preferred', [], ''),
        ])

        match = glossary.prepare('concatenate cat 人工智能')

        self.assertEqual('concatenate {{id_000000}} 人工智能', match.content)
        self.assertEqual(['cat', '人工智能'], [item.term.source for item in match.terms])

    def test_invalid_tsv_reports_actionable_line(self):
        path = self.write('terms.tsv', 'source\ttarget\tmode\tvariants_json\tcategory\n'
                          'bad\t坏\twrong\t[]\t\n')
        with self.assertRaisesRegex(GlossaryError, 'line 2.*mode'):
            Glossary(Base.placeholder).load(path)
