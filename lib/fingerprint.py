import hashlib
import json
from dataclasses import dataclass
from collections.abc import Mapping
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .utils import uid


_SENSITIVE_QUERY_TOKENS = (
    'api_key', 'apikey', 'authorization', 'credential', 'key', 'password',
    'secret', 'signature', 'token')
QUALITY_PIPELINE_VERSION = 5


@dataclass(frozen=True)
class CacheIdentity:
    value: str
    legacy_value: str
    source_sha256: str
    profile_sha256: str


def sha256_file(path, chunk_size=1024 * 1024):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        while True:
            chunk = stream.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def canonical_sha256(value):
    data = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
        allow_nan=False).encode('utf-8')
    return hashlib.sha256(data).hexdigest()


def sanitize_endpoint(endpoint):
    if not endpoint:
        return endpoint
    parsed = urlsplit(endpoint)
    if not parsed.scheme or not parsed.netloc:
        return endpoint

    hostname = parsed.hostname or ''
    if ':' in hostname and not hostname.startswith('['):
        hostname = '[%s]' % hostname
    try:
        port = parsed.port
    except ValueError:
        port = None
    netloc = hostname if port is None else '%s:%s' % (hostname, port)
    query = [
        (key, value) for key, value in parse_qsl(
            parsed.query, keep_blank_values=True)
        if not _is_sensitive_query_key(key)]
    return urlunsplit((
        parsed.scheme, netloc, parsed.path, urlencode(sorted(query)),
        parsed.fragment))


def _is_sensitive_query_key(key):
    normalized = key.casefold().replace('-', '_')
    return any(token in normalized for token in _SENSITIVE_QUERY_TOKENS)


def build_cache_identity(input_path, profile, legacy_parts):
    source_sha256 = sha256_file(input_path)
    profile_sha256 = canonical_sha256(profile)
    return CacheIdentity(
        value=uid(source_sha256, profile_sha256),
        legacy_value=uid(*legacy_parts),
        source_sha256=source_sha256,
        profile_sha256=profile_sha256)


def build_translation_profile(
        translator, fallback_translator, source_lang, target_lang,
        merge_length, encoding, glossary_path, refusal_keywords,
        repair_enabled, repair_attempts, warning_repair_enabled=True):
    glossary_sha256 = None
    if glossary_path:
        try:
            glossary_sha256 = sha256_file(glossary_path)
        except OSError:
            pass
    return {
        'version': 1,
        'primary': translator.cache_profile(),
        'fallback': fallback_translator.cache_profile()
        if fallback_translator is not None else None,
        'source_lang': source_lang,
        'target_lang': target_lang,
        'merge_length': str(merge_length),
        'encoding': encoding,
        'glossary_sha256': glossary_sha256,
        'refusal_keywords': list(refusal_keywords or []),
        'repair_enabled': bool(repair_enabled),
        'repair_attempts': int(repair_attempts),
        'warning_repair_enabled': bool(warning_repair_enabled),
        'quality_pipeline_version': QUALITY_PIPELINE_VERSION,
    }
