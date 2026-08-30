import tempfile
import unittest
from pathlib import Path

from ...engines.base import Base
from ...lib.fingerprint import (
    QUALITY_PIPELINE_VERSION, build_cache_identity, build_translation_profile,
    canonical_sha256, sha256_file)


class ProfileEngine(Base):
    name = 'Profile engine'
    endpoint = 'https://api.example.test/v1/chat?key=super-secret&version=1'
    model = 'model-a'
    prompt = 'Translate <slang> to <tlang>.'
    sampling = 'temperature'
    temperature = 0.2


class TestFingerprint(unittest.TestCase):
    def test_quality_pipeline_version_is_five(self):
        self.assertEqual(5, QUALITY_PIPELINE_VERSION)

    def test_canonical_hash_ignores_mapping_order(self):
        self.assertEqual(
            canonical_sha256({'outer': {'b': 2, 'a': 1}, 'items': [3, 2]}),
            canonical_sha256({'items': [3, 2], 'outer': {'a': 1, 'b': 2}}))

    def test_file_hash_and_identity_change_when_source_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'book.epub'
            source.write_bytes(b'first edition')
            profile = {'engine': 'Example', 'target_lang': 'Chinese'}
            first = build_cache_identity(
                str(source), profile, ['path', 'Example', 'Chinese'])

            source.write_bytes(b'second edition')
            second = build_cache_identity(
                str(source), profile, ['path', 'Example', 'Chinese'])

        self.assertNotEqual(first.source_sha256, second.source_sha256)
        self.assertNotEqual(first.value, second.value)
        self.assertEqual(first.legacy_value, second.legacy_value)

    def test_semantic_profile_changes_change_only_profile_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'book.epub'
            source.write_bytes(b'book bytes')
            base = build_cache_identity(
                str(source), {'engine': 'Example', 'model': 'a'}, ['legacy'])
            changed = build_cache_identity(
                str(source), {'engine': 'Example', 'model': 'b'}, ['legacy'])

        self.assertEqual(base.source_sha256, changed.source_sha256)
        self.assertNotEqual(base.profile_sha256, changed.profile_sha256)
        self.assertNotEqual(base.value, changed.value)

    def test_engine_profile_excludes_credentials_and_sanitizes_endpoint(self):
        engine = ProfileEngine()
        engine.set_source_lang('English')
        engine.set_target_lang('Chinese')
        engine.api_key = 'another-secret'
        engine.headers = {'Authorization': 'Bearer header-secret'}

        profile = engine.cache_profile()
        serialized = repr(profile)

        self.assertEqual(
            'https://api.example.test/v1/chat?version=1',
            profile['endpoint'])
        self.assertNotIn('super-secret', serialized)
        self.assertNotIn('another-secret', serialized)
        self.assertNotIn('header-secret', serialized)
        self.assertEqual('model-a', profile['model'])
        self.assertEqual('English', profile['source_lang'])
        self.assertEqual('Chinese', profile['target_lang'])

    def test_sha256_file_matches_known_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'book.epub'
            source.write_bytes(b'abc')
            self.assertEqual(
                'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad',
                sha256_file(str(source)))

    def test_translation_profile_tracks_semantic_inputs_not_credentials(self):
        primary = ProfileEngine()
        primary.set_source_lang('English')
        primary.set_target_lang('Chinese')
        fallback = ProfileEngine()
        fallback.name = 'Fallback engine'
        fallback.set_source_lang('English')
        fallback.set_target_lang('Chinese')

        with tempfile.TemporaryDirectory() as directory:
            glossary = Path(directory) / 'terms.txt'
            glossary.write_text('source\ntarget', encoding='utf-8')
            profile = build_translation_profile(
                primary, fallback, 'English', 'Chinese', '1800', 'utf-8',
                str(glossary), ['cannot translate'], True, 2, True)
            changed = build_translation_profile(
                primary, fallback, 'English', 'Chinese', '1800', 'utf-8',
                str(glossary), ['cannot translate'], False, 2, True)
            warning_changed = build_translation_profile(
                primary, fallback, 'English', 'Chinese', '1800', 'utf-8',
                str(glossary), ['cannot translate'], True, 2, False)

        self.assertEqual('Profile engine', profile['primary']['engine'])
        self.assertEqual('Fallback engine', profile['fallback']['engine'])
        self.assertIn('glossary_sha256', profile)
        self.assertTrue(profile['warning_repair_enabled'])
        self.assertEqual(
            QUALITY_PIPELINE_VERSION, profile['quality_pipeline_version'])
        self.assertNotIn('super-secret', repr(profile))
        self.assertNotEqual(canonical_sha256(profile), canonical_sha256(changed))
        self.assertNotEqual(
            canonical_sha256(profile), canonical_sha256(warning_changed))
