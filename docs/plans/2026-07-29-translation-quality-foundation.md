# Translation Quality Foundation v2.6.0 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Ship a backward-compatible v2.6.0 that prevents unsafe cache reuse, detects objectively suspicious translations, gives users a durable Needs Review queue, repairs structural LLM failures conservatively, and supports exact, inflectable, and preferred glossary terms.

**Architecture:** Keep deterministic checks and persistence provider-neutral in `lib/`, while adding an opt-in, request-scoped prompt-context interface to the three built-in GenAI engines. Compute cache identities from source bytes and a secret-free translation profile; import matching legacy translations by paragraph hash without deleting old databases. Run structural validation before glossary restoration, accept a repair only when it removes every blocking structural finding, then run final quality checks and persist findings for both Advanced and background translation.

**Tech Stack:** Python 3.8.5+, Calibre plugin APIs, Qt/PyQt, SQLite, gettext, `hashlib`, `dataclasses`, `csv`, `json`, `unittest`.

## Scope and release gates

This release includes:

- Content- and configuration-aware cache identity.
- Non-destructive import of matching translations from legacy caches.
- Deterministic checks for empty output, unchanged output, placeholders,
  merged-segment alignment, URLs, numbers, suspicious length, and repetition.
- Persistent `clean`, `needs_review`, and `approved` review states.
- A Needs Review filter, quality details, and review actions in Advanced mode.
- At most two LLM structural-repair attempts using the engine that returned the
  candidate.
- Legacy glossary files plus a new TSV format with `exact`, `inflectable`, and
  `preferred` entries.

This release deliberately does not include:

- Cross-chapter conversational memory.
- Semantic scoring by a second model.
- Automatic stylistic refinement or patch-based prose rewriting.
- Provider-native JSON-schema probing.
- Automatic replacement of a structurally invalid translation with a merely
  "better" but still invalid repair candidate.
- Language-identification dependencies.

Release gates:

- All existing Calibre-context tests continue to pass.
- Existing simple two-line glossary files keep their current behavior.
- API keys, authorization headers, proxy credentials, and passwords never
  enter a fingerprint payload, cache metadata, or log.
- No old cache database is deleted or modified during migration.
- A repair candidate is accepted only when deterministic structural validation
  reports zero blocking findings.
- Background conversion still produces output when only warnings remain, but
  logs a summary; Advanced mode asks for confirmation when unresolved review
  items remain.

## Fixed design decisions

### Cache identity and legacy preservation

Create one shared cache-identity path for `advanced.py` and
`lib/conversion.py`:

```python
@dataclass(frozen=True)
class CacheIdentity:
    value: str
    legacy_value: str
    source_sha256: str
    profile_sha256: str
```

The new identity is `uid(source_sha256 + profile_sha256)`. The canonical
translation profile contains:

- Primary and fallback engine names.
- Endpoint, model, prompt, sampling mode, and sampling value.
- Source and target languages.
- Merge enabled state and merge length.
- Input encoding.
- Refusal-keyword configuration.
- Glossary file SHA-256 and parser version.
- Repair enabled state, attempt limit, and quality-pipeline version.

It never contains credential fields. `Base.cache_profile()` exposes only an
explicit allowlist; URL normalization removes embedded credentials and
credential-like query parameters (`key`, `token`, `secret`, `signature`);
`CustomTranslate.cache_profile()` includes the request shape and response
expression but excludes all request headers.

When the new database is fresh and the old path-derived database exists:

1. Extract current paragraphs into the new database.
2. Open the old database read-only.
3. Import only translations whose paragraph `md5` and `original` text both
   match exactly.
4. Mark imported rows `needs_review` with `legacy_profile_unknown`.
5. Leave the old database untouched.

### Quality data model

Do not add columns to the existing `cache` table because legacy validation and
migration depend on its exact ten-column shape. Add a separate table:

```sql
CREATE TABLE IF NOT EXISTS quality (
    paragraph_id UNIQUE NOT NULL,
    flags TEXT NOT NULL DEFAULT '[]',
    details TEXT NOT NULL DEFAULT '{}',
    review_state TEXT NOT NULL DEFAULT 'unreviewed',
    updated_at TEXT
)
```

Use `CACHE_SCHEMA_VERSION = 1` with `PRAGMA user_version`; keep it separate from
the existing filesystem `CACHE_MIGRATION_VERSION`. Schema creation is
transactional and idempotent. Deleting a paragraph also deletes its quality
row explicitly.

Review-state rules:

- `unreviewed`: no translation has been checked yet.
- `clean`: the current translation has no findings.
- `needs_review`: at least one warning/blocking finding exists.
- `approved`: the user explicitly accepted the current translation.
- Any translation retry or manual edit clears `approved` and recomputes state.

### Validation and repair order

For each paragraph:

1. Match glossary terms and replace only `exact` terms with placeholders.
2. Pass per-paragraph `inflectable` and `preferred` hints as a prompt suffix
   when the engine supports prompt context.
3. Translate and fully collect streaming output.
4. Validate merge and glossary placeholders against the pre-translation text.
5. If blocking structural findings exist, make at most the configured number
   of repair calls.
6. Accept the first candidate with zero blocking structural findings; otherwise
   retain the original model output.
7. Restore exact glossary placeholders.
8. Run final deterministic checks against the original paragraph.
9. Store translation, engine, language, findings, details, and review state
   before emitting the normal callback.

Checks and severities:

| Code | Default severity | Rule |
| --- | --- | --- |
| `empty_output` | blocking | Non-empty source produced blank output. |
| `placeholder_mismatch` | blocking | Placeholder multisets differ. |
| `segment_mismatch` | blocking | Merged source/output segment counts differ. |
| `url_mismatch` | warning | URL multisets differ. |
| `number_mismatch` | warning | Conservative numeric-token multisets differ. |
| `unchanged_output` | warning | Normalized source equals normalized output. |
| `length_outlier` | warning | Output/source character ratio is outside 0.15–5.0. |
| `repetition` | warning | A repeated phrase or output block crosses the fixed threshold. |
| `legacy_profile_unknown` | warning | Translation came from a matching legacy row. |

Do not attempt target-language detection in v2.6.0.

### Prompt context and structural repair

Keep `Base.translate(content)` backward compatible. Add:

```python
@dataclass(frozen=True)
class PromptContext:
    system_suffix: str = ''
    system_override: str | None = None

class Base:
    supports_prompt_context = False

    def translate_with_context(
            self, content: str, context: PromptContext):
        raise UnsupportedFeature(...)
```

Refactor the existing request portion of `Base.translate()` into
`_translate_body(body)` so ChatGPT, Claude, and Gemini can build a request body
with a local `PromptContext` and reuse networking, proxy, retry, and token
capture behavior. Never mutate `self.prompt`, model configuration, or shared
engine state during a request.

The repair response uses strict sentinel tags:

```text
<REPAIRED_TRANSLATION>
...
</REPAIRED_TRANSLATION>
```

The prompt includes the original source, invalid translation, exact structural
findings, expected placeholder tokens, and expected segment count. It forbids
explanations and semantic additions. Missing/duplicated tags are a failed
repair response.

## Task 0: Create an isolated implementation worktree and record the baseline

**Files:**

- Verify: entire repository
- Worktree: `.worktrees/v260-translation-quality`

**Interfaces:**

- Consumes: clean `master` at `364ca094af38d1c1a048503c3f43f6a4cc62c869`.
- Produces: branch `codex/v260-translation-quality` in an ignored worktree.

- [ ] **Step 1: Verify the base and ignored worktree directory**

```bash
git status --short --branch
git rev-parse HEAD
git check-ignore -v .worktrees
```

Expected: `master...fork/master`, no tracked changes, the expected commit, and
`.worktrees/` ignored by `.git/info/exclude`.

- [ ] **Step 2: Create the worktree**

```bash
git worktree add .worktrees/v260-translation-quality \
  -b codex/v260-translation-quality
cd .worktrees/v260-translation-quality
```

Expected: the new branch is checked out only in the new worktree.

- [ ] **Step 3: Run the untouched baseline suite**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v260-baseline.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py
```

Expected: every existing test passes. Record the test count and any pre-existing
warning before changing code.

## Task 1: Add secret-free cache fingerprints and one shared identity builder

**Files:**

- Create: `lib/fingerprint.py`
- Modify: `engines/base.py`
- Modify: `engines/custom.py`
- Modify: `lib/translation.py`
- Modify: `advanced.py`
- Modify: `lib/conversion.py`
- Create: `tests/lib/test_fingerprint.py`
- Modify: `tests/lib/test_engine.py`
- Modify: `tests/lib/test_conversion.py`

**Interfaces:**

- Produces: `sha256_file()`, `canonical_sha256()`, `CacheIdentity`,
  `build_cache_identity()`, `Base.cache_profile()`.
- Preserves: `Base.translate(content)` and current cache metadata.

- [ ] **Step 1: Write failing canonicalization and privacy tests**

Cover:

- Same bytes and semantically equal dictionaries produce the same hashes.
- Dictionary insertion order does not affect the result.
- Changing source bytes changes `source_sha256` and cache identity.
- Changing model, prompt, endpoint, source language, target language, glossary
  bytes, fallback engine, merge length, or repair settings changes
  `profile_sha256`.
- Changing only API keys, authorization headers, proxy credentials, request
  timeout, or concurrency does not change `profile_sha256`.
- `repr(identity)`, stored metadata, and logs contain no supplied secret.
- Legacy identity exactly matches the current path-derived formula.

- [ ] **Step 2: Run the new tests and observe failure**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v260-fingerprint-red.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" \
  calibre-debug -e test.py -- test_fingerprint.py test_engine.py
```

Expected: failures report missing fingerprint/profile interfaces.

- [ ] **Step 3: Implement canonical hashing and engine profiles**

Use UTF-8 canonical JSON with sorted keys and compact separators. Stream file
hashing in fixed-size binary chunks. `Base.cache_profile()` must construct a
new allowlisted dictionary and must not sanitize an unrestricted config after
the fact.

`CustomTranslate.cache_profile()` may include:

```python
{
    'name': self.name,
    'endpoint': self.endpoint,
    'method': self.method,
    'request_data': self.request.get('data'),
    'response': self.response,
}
```

Do not include `request.headers`.

- [ ] **Step 4: Replace both cache-ID formulas**

Instantiate/configure the same primary and fallback engine profiles used for
translation, then call `build_cache_identity()` from both
`PreparationWorker._perform_work()` and `convert_item()`. Store:

```text
source_sha256
profile_sha256
quality_pipeline_version
cache_identity_version
```

in `info`.

- [ ] **Step 5: Run focused tests**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v260-fingerprint-green.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- \
  test_fingerprint.py test_engine.py test_conversion.py
```

Expected: all focused tests pass, including Advanced/background identity
parity.

- [ ] **Step 6: Commit**

```bash
git add lib/fingerprint.py engines/base.py engines/custom.py \
  lib/translation.py advanced.py lib/conversion.py \
  tests/lib/test_fingerprint.py tests/lib/test_engine.py \
  tests/lib/test_conversion.py
git commit -m "feat: fingerprint translation cache profiles"
```

## Task 2: Add the quality schema and non-destructive legacy import

**Files:**

- Modify: `lib/cache.py`
- Modify: `advanced.py`
- Modify: `lib/conversion.py`
- Modify: `tests/lib/test_cache.py`
- Modify: `tests/lib/test_conversion.py`

**Interfaces:**

- Produces: `QualityRecord`, `TranslationCache.get_quality()`,
  `set_quality()`, `set_review_state()`, and
  `import_matching_translations(legacy_identity)`.
- Preserves: exact `CACHE_COLUMNS`, exact `INFO_COLUMNS`, and old database
  files.

- [ ] **Step 1: Write failing schema and migration tests**

Cover:

- Opening a version-0 database creates `quality` and sets `user_version = 1`.
- Reopening is idempotent.
- Existing ten-column cache rows and `info` values remain byte-for-byte equal.
- `_cache_database_status()` accepts both legacy databases and upgraded
  databases.
- Deleting/ignoring behavior remains compatible; deleting removes quality.
- Quality JSON is validated as a list/dictionary on read; corrupt JSON falls
  back to a safe `needs_review` record instead of crashing the UI.
- Read/write access from worker callbacks is guarded by the cache lock already
  used for the shared SQLite connection, or a new `threading.RLock`.

- [ ] **Step 2: Write failing legacy-import tests**

Create old and new databases containing:

- One uniquely matching `md5`: translation imports.
- No matching `md5`: no import.
- Same `md5` but different original text: no import.
- Existing translation in the new cache: never overwritten.
- Imported row: `needs_review` plus `legacy_profile_unknown`.
- Old database bytes: unchanged before/after import.

- [ ] **Step 3: Run the cache tests and observe failure**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v260-cache-red.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- test_cache.py
```

Expected: missing quality and import APIs fail.

- [ ] **Step 4: Implement the transactional schema migration**

Create the table inside `BEGIN IMMEDIATE` / commit, roll back on error, and set
`PRAGMA user_version` only after successful creation. Extend `Paragraph` with
runtime fields:

```python
self.quality_flags = []
self.quality_details = {}
self.review_state = 'unreviewed'
```

Enrich `paragraph()`, `get_paragraphs()`, and `all_paragraphs()` from the
quality table without changing the main row tuple.

- [ ] **Step 5: Implement read-only, paragraph-hash legacy import**

Use SQLite `mode=ro`; select only translated rows; require a unique match; write
to the new database in one transaction. Integrate import immediately after
`cache.save(original_group)` in Advanced, EPUB, SRT, and PGN preparation paths.

- [ ] **Step 6: Run focused migration tests**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v260-cache-green.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- \
  test_cache.py test_conversion.py
```

Expected: all focused tests pass and source legacy database hashes are
unchanged.

- [ ] **Step 7: Commit**

```bash
git add lib/cache.py advanced.py lib/conversion.py \
  tests/lib/test_cache.py tests/lib/test_conversion.py
git commit -m "feat: persist translation quality state"
```

## Task 3: Implement deterministic quality validation

**Files:**

- Create: `lib/quality.py`
- Create: `tests/lib/test_quality.py`
- Modify: `tests/lib/test_cache.py`

**Interfaces:**

- Produces: `QualityFinding`, `QualityReport`,
  `TranslationQualityValidator.validate_structural()`, and
  `validate_final()`.

- [ ] **Step 1: Write a failing table-driven validator suite**

Include positive and negative cases for every finding code. Important edge
cases:

- Duplicate placeholders are compared as multisets, not sets.
- Placeholder order changes are reported in details but are blocking only when
  the engine/merge contract requires order.
- Numbers include decimals, signs, percentages, and comma-grouped forms without
  treating digits inside `{{id_000001}}` as prose numbers.
- URLs strip trailing sentence punctuation but preserve query strings.
- CJK unchanged text and Latin case/whitespace normalization.
- One-character and very short paragraphs do not trigger noisy ratio checks.
- Repetition checks never mutate or reinterpret digits.
- Findings serialize to deterministic JSON and round-trip through
  `QualityRecord`.

- [ ] **Step 2: Run the tests and observe failure**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v260-quality-red.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" \
  calibre-debug -e test.py -- test_quality.py
```

Expected: module/import failures.

- [ ] **Step 3: Implement immutable findings and pure validators**

Validators receive all thresholds and separator/placeholder rules explicitly;
they do not read global config. `QualityReport` exposes:

```python
report.blocking
report.warnings
report.needs_review
report.to_record()
```

Keep warning messages translatable at the UI boundary; store stable codes and
machine-readable details in SQLite.

- [ ] **Step 4: Run focused tests**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v260-quality-green.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- \
  test_quality.py test_cache.py
```

Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add lib/quality.py tests/lib/test_quality.py tests/lib/test_cache.py
git commit -m "feat: detect suspicious translation output"
```

## Task 4: Add request-scoped prompt context to built-in GenAI engines

**Files:**

- Modify: `engines/base.py`
- Modify: `engines/genai.py`
- Modify: `engines/openai.py`
- Modify: `engines/anthropic.py`
- Modify: `engines/google.py`
- Modify: `lib/exception.py`
- Modify: `tests/lib/test_engine.py`

**Interfaces:**

- Produces: `PromptContext`, `Base._translate_body()`,
  `Base.translate_with_context()`, and GenAI context support.
- Preserves: every existing `translate(content)` and `get_body(text)` call.

- [ ] **Step 1: Write failing engine-contract tests**

For ChatGPT, Claude, and Gemini assert:

- `system_suffix` is present exactly once.
- `system_override` replaces, rather than appends to, the normal translator
  prompt.
- Two concurrent calls with different contexts do not leak text into each
  other.
- A following plain `translate(content)` uses the original prompt.
- Existing model/sampling/stream options remain present.
- A non-GenAI engine raises the explicit unsupported-context exception without
  making a request.
- Token usage is attributed to context calls through the normal request path.

- [ ] **Step 2: Run the tests and observe failure**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v260-context-red.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" \
  calibre-debug -e test.py -- test_engine.py
```

Expected: missing context interfaces fail.

- [ ] **Step 3: Refactor networking without behavior changes**

Move the body-to-response portion of `Base.translate()` to
`_translate_body(body)`. First run existing engine tests to prove the refactor
alone does not alter request behavior.

- [ ] **Step 4: Implement local body builders**

Add provider-specific helpers that take a `PromptContext` argument and return a
body without mutating instance fields. Keep context calls stream-compatible;
the caller may collect the generator before validation.

- [ ] **Step 5: Run engine and translation tests**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v260-context-green.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- \
  test_engine.py test_translation.py
```

Expected: all old and new tests pass.

- [ ] **Step 6: Commit**

```bash
git add engines/base.py engines/genai.py engines/openai.py \
  engines/anthropic.py engines/google.py lib/exception.py \
  tests/lib/test_engine.py
git commit -m "feat: support request scoped translation prompts"
```

## Task 5: Replace the glossary parser with three-mode, per-paragraph matching

**Files:**

- Create: `lib/glossary.py`
- Modify: `lib/translation.py`
- Modify: `setting.py`
- Create: `tests/lib/test_glossary.py`
- Modify: `tests/lib/test_translation.py`
- Create: `tests/test_setting.py`

**Interfaces:**

- Produces: `GlossaryTerm`, `GlossaryMatch`, `Glossary.load()`,
  `prepare(content)`, and `restore(content, match)`.
- Preserves: `Glossary(translator.placeholder)` import from
  `lib.translation` during a one-release compatibility window.

- [ ] **Step 1: Define and test both file formats**

Legacy `.txt` remains blank-line-separated source/target pairs and defaults to
`exact`.

New `.tsv` requires this header:

```text
source	target	mode	variants_json	category
```

`mode` is `exact`, `inflectable`, or `preferred`; `variants_json` is an empty
cell or a JSON string array. Tests cover UTF-8 BOM, CRLF, quoted tab fields,
invalid modes, malformed JSON, duplicate source/variant collisions, and useful
line-numbered errors.

- [ ] **Step 2: Write failing matching and prompt tests**

Cover:

- Longest source/variant match wins.
- Latin terms respect word boundaries; CJK terms match without spaces.
- Only terms present in the current paragraph are included.
- `exact` creates/restores placeholders.
- `inflectable` and `preferred` do not replace source text.
- Prompt output is deterministic, deduplicated, and XML/JSON-neutral plain
  text.
- Engines without prompt context still honor `exact`; prompt-only terms produce
  one visible warning per translation job, not per paragraph.
- Simple legacy files reproduce existing replacement/restore behavior.

- [ ] **Step 3: Run the glossary tests and observe failure**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v260-glossary-red.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- \
  test_glossary.py test_translation.py test_setting.py
```

Expected: new format and matching tests fail.

- [ ] **Step 4: Implement parser, matcher, and compatibility export**

Keep placeholder mappings request-local so concurrent paragraphs cannot share
indices or restoration state. Build the prompt suffix only from matched
`inflectable`/`preferred` terms.

- [ ] **Step 5: Validate glossary files in Settings**

The chooser accepts `*.txt` and `*.tsv`. Saving settings parses the selected
file and displays the first actionable line error instead of silently loading
an empty glossary.

- [ ] **Step 6: Run focused tests**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v260-glossary-green.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- \
  test_glossary.py test_translation.py test_setting.py
```

Expected: all tests pass.

- [ ] **Step 7: Commit**

```bash
git add lib/glossary.py lib/translation.py setting.py \
  tests/lib/test_glossary.py tests/lib/test_translation.py \
  tests/test_setting.py
git commit -m "feat: add contextual glossary modes"
```

## Task 6: Implement the bounded structural-repair loop

**Files:**

- Create: `lib/repair.py`
- Create: `tests/lib/test_repair.py`
- Modify: `lib/translation.py`
- Modify: `tests/lib/test_translation.py`

**Interfaces:**

- Produces: `RepairPolicy`, `StructuralRepairer.repair()`,
  `parse_repair_response()`.
- Consumes: `PromptContext` and structural `QualityReport`.

- [ ] **Step 1: Write failing parser and policy tests**

Cover:

- Exactly one complete sentinel block parses.
- Missing, duplicate, nested, or trailing explanatory output fails.
- Repair prompt contains source, candidate, expected placeholders, expected
  segment count, and finding codes.
- No call occurs when there are only warnings.
- Unsupported engines skip repair and preserve the initial output.
- Attempt count is bounded at 0–2.
- Each candidate is revalidated.
- A fully valid candidate is accepted.
- A lower-error but still blocking candidate is not accepted.
- A failed/empty repair never replaces the original candidate.
- Cancellation and reached token limit stop further attempts.

- [ ] **Step 2: Run tests and observe failure**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v260-repair-red.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- \
  test_repair.py test_translation.py
```

Expected: repair module/interfaces are missing.

- [ ] **Step 3: Implement a pure parser and conservative policy**

The repairer receives callables for translation, cancellation, and token
budget; it does not know about Qt or SQLite. Keep every rejected candidate and
its finding codes in `quality_details['repair_attempts']`, but do not store full
book text or prompts there.

- [ ] **Step 4: Integrate with the engine that produced the candidate**

The existing primary/fallback selection returns the actual engine. Use that
engine for repair. A repair failure is a quality outcome, not a translation
exception; the original translation continues to final validation.

- [ ] **Step 5: Run focused tests**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v260-repair-green.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- \
  test_repair.py test_translation.py test_engine.py
```

Expected: all tests pass, including token/fallback regressions.

- [ ] **Step 6: Commit**

```bash
git add lib/repair.py lib/translation.py \
  tests/lib/test_repair.py tests/lib/test_translation.py
git commit -m "feat: repair structural translation failures"
```

## Task 7: Wire validation, glossary context, and quality persistence into the pipeline

**Files:**

- Modify: `lib/translation.py`
- Modify: `lib/cache.py`
- Modify: `lib/conversion.py`
- Modify: `advanced.py`
- Modify: `tests/lib/test_translation.py`
- Modify: `tests/lib/test_conversion.py`
- Modify: `tests/lib/test_handler.py`

**Interfaces:**

- Consumes: glossary preparation, repair policy, validator, quality cache.
- Produces: one ordered `Translation.translate_paragraph()` pipeline and a
  background quality summary.

- [ ] **Step 1: Write failing end-to-end paragraph tests**

Use fake streaming and non-streaming engines to cover:

- Exact glossary placeholders are structurally checked before restoration.
- Contextual terms reach only context-capable engines.
- The engine that actually succeeds after fallback supplies engine metadata and
  performs repair.
- Valid repair is restored and final-validated.
- Invalid repair retains initial output and persists blocking findings.
- Token usage includes repair calls.
- Cached paragraphs retain prior quality; forced retranslation recomputes it.
- Manual callbacks observe populated quality fields.
- Concurrent paragraphs keep separate glossary maps and repair details.

- [ ] **Step 2: Run tests and observe failure**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v260-pipeline-red.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- \
  test_translation.py test_conversion.py test_handler.py
```

Expected: pipeline-order/persistence assertions fail.

- [ ] **Step 3: Implement the ordered pipeline**

Remove the current best-effort `Paragraph.do_aligment()` mutation from the
automatic translation path. Keep `is_alignment()` for display compatibility.
Do not invent blank lines to make a structurally invalid model response appear
valid.

Set quality data on `Paragraph` before the existing callback so
`TranslationCache.update_paragraph()` commits translation and quality in one
transaction.

- [ ] **Step 4: Add background summary logging**

At job completion log counts for clean, warning, blocking, repaired, and
legacy-imported paragraphs. Warnings do not fail conversion. Existing
translation exceptions and token-limit cancellation behavior remain unchanged.

- [ ] **Step 5: Run focused integration tests**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v260-pipeline-green.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- \
  test_translation.py test_conversion.py test_handler.py test_cache.py
```

Expected: all tests pass.

- [ ] **Step 6: Commit**

```bash
git add lib/translation.py lib/cache.py lib/conversion.py advanced.py \
  tests/lib/test_translation.py tests/lib/test_conversion.py \
  tests/lib/test_handler.py
git commit -m "feat: persist translation quality outcomes"
```

## Task 8: Add the Needs Review workflow to Advanced mode

**Files:**

- Modify: `components/table.py`
- Modify: `components/indicator.py`
- Modify: `advanced.py`
- Create: `tests/test_advanced_quality.py`
- Modify: `tests/test_advanced_retry.py`

**Interfaces:**

- Produces: quality column/tooltips, Needs Review filter, review details,
  approve/reset actions, unresolved-output confirmation.

- [ ] **Step 1: Write failing UI-state tests**

Test Qt behavior without real network calls:

- `quality_flags` render a localized summary and tooltip.
- Needs Review filter shows only `needs_review`.
- `approved` remains visible under Translated but not Needs Review.
- Blocking findings use red; warnings use orange; non-aligned compatibility
  remains yellow; clean translations remain green.
- Context-menu `Mark reviewed` changes selected translated rows to `approved`.
- `Reset review status` recomputes from current findings.
- Editing a translation reruns validation, clears prior approval, persists the
  new record, and refreshes the table.
- Retrying translation clears approval before work starts.
- Output prompts once with unresolved warning/blocking counts.

- [ ] **Step 2: Run tests and observe failure**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v260-ui-red.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- \
  test_advanced_quality.py test_advanced_retry.py
```

Expected: new UI controls/states are missing.

- [ ] **Step 3: Add table and indicator behavior**

Add a fifth `Quality` column sized to contents while `Original` remains
stretched. Add `orange = Needs review` to `StatusColor`. Centralize row color
selection so alignment and quality states do not overwrite each other in
different signal orders.

- [ ] **Step 4: Add filter, details, and review actions**

The Review tab shows localized finding names plus compact details. Store only
stable codes in SQLite. Context actions operate on all selected rows and are
disabled while translation is active.

- [ ] **Step 5: Revalidate manual edits**

Use the same final validator and the current engine separator. Do not run the
LLM repair loop for a user edit. Empty edits remain allowed but become
`needs_review`.

- [ ] **Step 6: Run focused UI tests**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v260-ui-green.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- \
  test_advanced_quality.py test_advanced_retry.py test_cache.py
```

Expected: all tests pass.

- [ ] **Step 7: Commit**

```bash
git add components/table.py components/indicator.py advanced.py \
  tests/test_advanced_quality.py tests/test_advanced_retry.py
git commit -m "feat: add translation review queue"
```

## Task 9: Add repair settings, messages, and operator documentation

**Files:**

- Modify: `lib/config.py`
- Modify: `setting.py`
- Modify: `tests/lib/test_config.py`
- Modify: `tests/test_setting.py`
- Modify: `translations/message.pot`
- Modify: `translations/zh_CN.po`
- Modify: `translations/zh_CN.mo`
- Modify: `README.md`
- Modify: `README.zh-CN.md`

**Interfaces:**

- Produces: `structural_repair_enabled` and
  `structural_repair_attempts` settings.
- Documents: quality meanings, repair cost, glossary TSV schema, and legacy
  import behavior.

- [ ] **Step 1: Write failing config/UI tests**

Defaults:

```python
'structural_repair_enabled': True,
'structural_repair_attempts': 2,
```

The attempt control is constrained to 1–2 when enabled. Disabling repair makes
no extra LLM requests but leaves deterministic validation active.

- [ ] **Step 2: Run config tests and observe failure**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v260-settings-red.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- \
  test_config.py test_setting.py
```

Expected: defaults and widgets are missing.

- [ ] **Step 3: Add settings with cost disclosure**

Place repair controls near glossary/translation behavior settings. The help
text must say a structurally invalid result can make up to two extra calls and
consume additional tokens.

- [ ] **Step 4: Update English and Chinese documentation**

Document:

- Which checks are deterministic and their false-positive trade-offs.
- Difference between warnings and blocking findings.
- Exact repair acceptance rule.
- TSV columns with one example per glossary mode.
- Non-context engines ignoring prompt-only modes.
- New cache identity and read-only legacy import.

- [ ] **Step 5: Extract, translate, and compile messages**

Use the repository's existing gettext extraction procedure, then:

```bash
/opt/homebrew/bin/msgfmt --check \
  -o translations/zh_CN.mo translations/zh_CN.po
/opt/homebrew/bin/msgfmt --check \
  -o /dev/null translations/message.pot
```

Expected: exit code 0; only existing template-header warnings are acceptable.

- [ ] **Step 6: Run focused tests and commit**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v260-settings-green.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- \
  test_config.py test_setting.py test_glossary.py
git diff --check
git add lib/config.py setting.py tests/lib/test_config.py \
  tests/test_setting.py translations/message.pot translations/zh_CN.po \
  translations/zh_CN.mo README.md README.zh-CN.md
git commit -m "docs: explain translation quality controls"
```

Expected: tests and whitespace check pass; commit succeeds.

## Task 10: Run regression, concurrency, and real-Calibre smoke validation

**Files:**

- Verify: entire repository
- Create outside repository: isolated Calibre configs and temporary EPUBs

**Interfaces:**

- Consumes: complete feature branch.
- Produces: repeatable evidence for cache safety, UI behavior, and output
  integrity.

- [ ] **Step 1: Run every focused quality test together**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v260-focused.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- \
  test_fingerprint.py test_cache.py test_quality.py test_glossary.py \
  test_repair.py test_translation.py test_engine.py test_handler.py \
  test_conversion.py test_advanced_quality.py test_advanced_retry.py \
  test_config.py test_setting.py
```

Expected: zero failures/errors.

- [ ] **Step 2: Run the full suite from a fresh isolated install**

```bash
full_cfg=$(mktemp -d /tmp/ebook-v260-full.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$full_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$full_cfg" calibre-debug -e test.py
```

Expected: all discovered tests pass.

- [ ] **Step 3: Stress request-local state**

Run the concurrency tests at least 50 iterations with distinct glossary terms
and prompt suffixes. Expected: no placeholder, prompt, quality, or token state
cross-contamination.

- [ ] **Step 4: Exercise legacy cache import in a disposable config**

Create a v2.5.1-format cache, copy its database hash, open the same synthetic
book under v2.6.0, and verify:

- Matching translated rows appear as Needs Review.
- Changed/nonmatching rows remain untranslated.
- The legacy database SHA-256 is unchanged.
- The new database contains source/profile metadata and schema version 1.

- [ ] **Step 5: Perform an Advanced-mode smoke test**

Using a disposable Calibre config and a small synthetic EPUB:

1. Translate merged text with a fake/local OpenAI-compatible endpoint that
   first drops a placeholder and then returns a valid repair.
2. Confirm one repair is shown in quality details and the accepted text is
   aligned.
3. Force a permanently invalid response and confirm Needs Review.
4. Approve one row, edit it, and confirm approval resets.
5. Filter Needs Review and confirm only unresolved rows remain.
6. Output after confirmation.

Expected: no UI crash, deadlock, or silent output blocking.

- [ ] **Step 6: Validate the output artifact**

For the generated EPUB:

```bash
unzip -t /absolute/path/to/output.epub
ebook-meta /absolute/path/to/output.epub
```

Also inspect with Calibre that spine content opens and translated XHTML
contains no leaked glossary or merge placeholders. If EPUBCheck is installed,
run it and distinguish pre-existing source warnings from new errors.

- [ ] **Step 7: Check the final diff**

```bash
git diff --check master...HEAD
git status --short
```

Expected: no whitespace errors and no untracked generated artifacts or
credentials.

## Task 11: Prepare and verify the v2.6.0 release candidate

**Files:**

- Modify: `__init__.py`
- Modify: `CHANGELOG.md`
- Verify: `.github/workflows/stable-release.yml`
- Create outside repository: release ZIP and checksum

**Interfaces:**

- Produces: version `(2, 6, 0)`, release notes, exact-commit ZIP, checksum.

- [ ] **Step 1: Set version and changelog**

Set:

```python
version = (2, 6, 0)
```

The changelog must mention cache fingerprinting/legacy import, deterministic
quality checks, Needs Review, conservative structural repair, glossary modes,
and possible extra token cost.

- [ ] **Step 2: Run metadata and full regression checks**

```bash
/opt/homebrew/bin/msgfmt --check \
  -o translations/zh_CN.mo translations/zh_CN.po
/opt/homebrew/bin/msgfmt --check \
  -o /dev/null translations/message.pot
git diff --check
release_cfg=$(mktemp -d /tmp/ebook-v260-release.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$release_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$release_cfg" calibre-debug -e test.py
```

Expected: translations compile, diff is clean, full suite passes.

- [ ] **Step 3: Commit release metadata**

```bash
git add __init__.py CHANGELOG.md
git commit -m "chore: prepare community v2.6.0 release"
```

- [ ] **Step 4: Build and checksum the exact candidate**

```bash
artifact_dir=$(mktemp -d /tmp/ebook-v260-artifact.XXXXXX)
git archive --format=zip \
  --output="$artifact_dir/Ebook-Translator-Calibre-Plugin_v2.6.0.zip" HEAD
shasum -a 256 \
  "$artifact_dir/Ebook-Translator-Calibre-Plugin_v2.6.0.zip" \
  > "$artifact_dir/Ebook-Translator-Calibre-Plugin_v2.6.0.zip.sha256"
shasum -a 256 -c \
  "$artifact_dir/Ebook-Translator-Calibre-Plugin_v2.6.0.zip.sha256"
```

Expected: checksum verifies.

- [ ] **Step 5: Install the exact ZIP and rerun tests**

```bash
zip_cfg=$(mktemp -d /tmp/ebook-v260-zip.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$zip_cfg" calibre-customize \
  -a "$artifact_dir/Ebook-Translator-Calibre-Plugin_v2.6.0.zip" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$zip_cfg" calibre-debug -e test.py
```

Expected: the release ZIP installs and all tests pass.

- [ ] **Step 6: Review before any push/tag**

Review `master...HEAD` defect-first, concentrating on:

- Secret-free fingerprint inputs.
- Legacy database immutability.
- SQLite migration/locking.
- Prompt-context concurrency.
- Repair acceptance and token accounting.
- Glossary placeholder isolation.
- Manual edit/retry review-state resets.
- Advanced output confirmation.

Resolve every Critical or Important finding and rerun Tasks 10–11 after the
last code change. Publishing, pushing, merging, tagging, and creating a GitHub
Release require a separate explicit user instruction.

## Suggested execution checkpoints

The tasks are intentionally ordered so each checkpoint is useful and
revertible:

1. Tasks 0–2: cache safety and persistence foundation.
2. Tasks 3–5: deterministic QA, prompt context, and glossary modes.
3. Tasks 6–8: repair loop and user-facing review workflow.
4. Tasks 9–11: documentation, real-Calibre validation, and release candidate.

Do not start Tasks 6–8 until Tasks 1–5 are green together. Do not change the
release version until every Task 10 check has passed.
