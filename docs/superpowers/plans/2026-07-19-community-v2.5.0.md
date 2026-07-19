# Community-maintained v2.5.0 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Publish a tested public v2.5.0 community build that integrates the four reviewed upstream pull requests plus crash recovery, stable cache migration, and literal personal-name translation.

**Architecture:** Start from the clean upstream commit `2232a7932ad51060611ae485c7d3fd17016dbef0`, preserve each reviewed feature as a traceable integration commit, and reconcile fallback-engine and token-budget behavior at their shared `Translation` boundary. The fork keeps the upstream plugin identity for drop-in installation, uses `master` as the community release line, and exposes `upstream-master` as the untouched synchronization reference.

**Tech Stack:** Python 3.10+, Calibre plugin APIs, Qt/PyQt, SQLite, gettext, GitHub Actions, GitHub Releases.

## Global Constraints

- Public repository: `yangguo/Ebook-Translator-Calibre-Plugin`.
- Release version: plugin tuple `(2, 5, 0)` and Git tag `v2.5.0`.
- Preserve plugin name `Ebook Translator` and identifier `ebook-translator`.
- Preserve GPLv3 and upstream attribution.
- Include plugin code only; exclude `standalone/`, internal `docs/plans/`, and unfinished experiments.
- Never install a development build into the user's normal Calibre configuration during validation.
- Never delete legacy cache databases automatically.
- Keep upstream-facing PR branches #591 through #594 unchanged.

---

### Task 1: Integrate the small-cache and model-discovery fixes

**Files:**
- Modify: `lib/cache.py`
- Modify: `setting.py`
- Test: `tests/lib/test_cache.py`
- Test: `tests/test_model_fetch_state.py`

**Interfaces:**
- Consumes: upstream cache and model-fetch behavior at commit `2232a79`.
- Produces: `TranslationCache.fresh` based on database contents and `ModelFetchState.begin(manual: bool)` / `finish(success: bool) -> bool`.

- [ ] **Step 1: Cherry-pick the reviewed small-cache commit**

```bash
git cherry-pick e1a48fc6b242fca89540e3b105d133995de9c003
```

Expected: commit applies without conflicts and adds the cache regression tests from PR #591.

- [ ] **Step 2: Run the cache tests**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v250-cache.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- test_cache.py
```

Expected: all cache tests pass, including valid databases smaller than 50 KB being treated as existing caches.

- [ ] **Step 3: Cherry-pick the reviewed model-discovery commit**

```bash
git cherry-pick 66fdf8b81ff9676bbfda6719ccc8e1c699658e78
```

Expected: commit applies without conflicts and adds `ModelFetchState` plus its tests from PR #592.

- [ ] **Step 4: Run the model-state tests and import Settings**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v250-models.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- test_model_fetch_state.py
```

Expected: automatic failures return `False`, manual failures return `True`, and completion clears the manual flag.

---

### Task 2: Integrate primary and fallback engines

**Files:**
- Modify: `lib/config.py`
- Modify: `lib/translation.py`
- Modify: `setting.py`
- Modify: `tests/lib/test_config.py`
- Modify: `tests/lib/test_translation.py`
- Modify: `translations/message.pot`
- Modify: `translations/zh_CN.po`
- Modify: `translations/zh_CN.mo`

**Interfaces:**
- Consumes: `get_engine_class(name)` and `get_translator(engine_class)`.
- Produces: `Translation(translator, glossary, fallback_translator=None, refusal_keywords=None, token_limit=0)` and `_translate_once(text) -> tuple[str | GeneratorType, Base]`.

- [ ] **Step 1: Cherry-pick the reviewed fallback-engine commit**

```bash
git cherry-pick c408ad401caae93b9639c81bdf7c96d55b960a82
```

Expected: PR #593 applies, preserving the already-integrated `ModelFetchState` code if `setting.py` conflicts. Resolve any settings conflict by retaining both model-fetch state and the primary/fallback engine controls.

- [ ] **Step 2: Verify the final fallback contract in `lib/translation.py`**

The constructor and fallback call must retain this shape:

```python
def __init__(self, translator, glossary, fallback_translator=None,
             refusal_keywords=None, token_limit=0):
    self.translator = translator
    self.glossary = glossary
    self.fallback_translator = fallback_translator
    self.refusal_keywords = [
        phrase.strip().casefold()
        for phrase in (refusal_keywords or []) if phrase.strip()]
```

The fallback output is authoritative and is not checked against primary-engine refusal phrases:

```python
return self._translate_with(
    self.fallback_translator, text, check_refusal=False), \
    self.fallback_translator
```

- [ ] **Step 3: Run focused fallback tests**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v250-fallback.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- test_translation.py test_config.py
```

Expected: primary errors, empty primary results, untranslated primary status, and configured refusal phrases use the fallback; fallback output containing a refusal-like phrase is accepted.

- [ ] **Step 4: Validate and compile translations**

```bash
/opt/homebrew/bin/msgfmt --check -o translations/zh_CN.mo translations/zh_CN.po
/opt/homebrew/bin/msgfmt --check -o /dev/null translations/message.pot
```

Expected: exit code 0; template-header warnings are acceptable.

---

### Task 3: Integrate token usage and reconcile it with fallback engines

**Files:**
- Modify: `advanced.py`
- Modify: `engines/anthropic.py`
- Modify: `engines/base.py`
- Modify: `engines/google.py`
- Modify: `engines/openai.py`
- Modify: `lib/conversion.py`
- Modify: `lib/handler.py`
- Create: `lib/token_usage.py`
- Modify: `lib/translation.py`
- Modify: `setting.py`
- Modify: `tests/lib/test_conversion.py`
- Modify: `tests/lib/test_engine.py`
- Create: `tests/lib/test_handler.py`
- Modify: `tests/lib/test_translation.py`
- Create: `tests/test_imports.py`
- Modify: `translations/message.pot`
- Modify: `translations/zh_CN.po`
- Modify: `translations/zh_CN.mo`

**Interfaces:**
- Consumes: fallback contract from Task 2.
- Produces: thread-safe `TokenCounter`, immutable `TokenUsage`, provider usage capture, `Handler.stopped_early`, and `Translation.handle(paragraphs) -> bool`.

- [ ] **Step 1: Cherry-pick the reviewed token commit and stop on conflicts**

```bash
git cherry-pick 202aebbdc7803dee9e7e042ac10c3b1c6989502e
```

Expected: conflicts are likely in `lib/translation.py`, `setting.py`, translation catalogs, and their tests. Do not choose either side wholesale.

- [ ] **Step 2: Resolve `Translation` around one combined constructor**

Retain this constructor signature:

```python
def __init__(self, translator, glossary, fallback_translator=None,
             refusal_keywords=None, token_limit=0):
```

Track any paid engine participating in the task:

```python
token_engines = [translator]
if fallback_translator is not None:
    token_engines.append(fallback_translator)
self.token_tracking = any(
    getattr(engine, 'free', False) is not True
    for engine in token_engines)
self.token_counter = TokenCounter(
    token_limit if self.token_tracking else 0)
```

Record usage against the engine that actually produced or attempted the request. A fallback request must not reuse the primary engine's thread-local usage state.

- [ ] **Step 3: Preserve soft-limit completion semantics**

`Handler` must expose whether content was actually canceled:

```python
self.stopped_early = False
```

Successful final requests may cross the soft limit and still complete. Failed or interrupted requests that cross it are incomplete. `Translation.handle()` must use:

```python
if usage['reached'] and handler.stopped_early:
    return False
```

Background conversion must raise before output only when `handle()` returns `False`.

- [ ] **Step 4: Preserve provider and compatibility rules**

Official OpenAI streaming requests opt into exact usage only for the official host:

```python
if self.stream:
    body.update(stream=True)
    if urlsplit(self.endpoint or '').hostname == 'api.openai.com':
        body.update(stream_options={'include_usage': True})
```

Custom OpenAI-compatible and Azure endpoints omit that option. Claude and Gemini capture streaming/non-streaming metadata, and Gemini accepts a usage-only terminal chunk. Invalid or missing provider usage falls back to a tokenizer-independent estimate; engines marked `free = True` emit no usage and ignore the limit.

- [ ] **Step 5: Resolve Settings and Advanced Mode without losing Task 1 or Task 2**

The Settings page must contain all of these independent controls:

```text
Primary Engine
Fallback Engine
Fallback Rules
Soft token limit per task
```

Retain `ModelFetchState`, make token limits unavailable for free engines, and keep the soft-limit tooltip that explains the current request may exceed the limit. Advanced Mode displays input/output/total usage and suppresses automatic retry only when `TranslationWorker.token_limit_reached` is true.

- [ ] **Step 6: Finish the conflict and run focused tests**

```bash
git add advanced.py engines lib setting.py tests translations
git cherry-pick --continue
task_cfg=$(mktemp -d /tmp/ebook-v250-token.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- test_engine.py test_translation.py test_handler.py test_conversion.py test_imports.py test_model_fetch_state.py
```

Expected: all focused tests pass, including final-request completion, failed-request stopping, streaming failure stopping, free-engine exclusion, fallback usage attribution, and UI imports.

---

### Task 4: Harden Qt thread ownership and worker cleanup

**Files:**
- Modify: `advanced.py`
- Modify: `components/chatgpt.py`
- Modify: `components/engine.py`
- Modify: `setting.py`
- Create: `tests/test_thread_lifecycle.py`

**Interfaces:**
- Consumes: `TranslationWorker` and `ModelWorker` from Tasks 1 through 3.
- Produces: per-dialog `QThread` instances and deterministic worker completion after unexpected exceptions.

- [ ] **Step 1: Add failing thread-ownership tests**

Create tests that assert thread attributes do not exist in each dialog class dictionary:

```python
thread_attributes = {
    AdvancedTranslation: (
        'preparation_thread', 'trans_thread', 'editor_thread'),
    ChatgptBatchTranslationManager: ('batch_thread',),
    EngineTester: ('usage_thread', 'translation_thread'),
    TranslationSetting: ('model_thread',),
}
for dialog_class, attributes in thread_attributes.items():
    for attribute in attributes:
        self.assertNotIn(attribute, dialog_class.__dict__)
```

- [ ] **Step 2: Run the new test and observe failure**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v250-threads-red.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- test_thread_lifecycle.py
```

Expected: FAIL because the upstream dialog classes share class-level threads.

- [ ] **Step 3: Move all thread creation into dialog constructors**

Use parent-owned per-instance threads:

```python
self.editor_thread = QThread(self)
self.trans_thread = QThread(self)
self.preparation_thread = QThread(self)
self.batch_thread = QThread(self)
self.usage_thread = QThread(self)
self.translation_thread = QThread(self)
self.model_thread = QThread(self)
```

Each line belongs only in the constructor of the dialog that owns that thread. Remove the corresponding class attributes.

- [ ] **Step 4: Make worker state exception-safe**

Wrap preparation and translation entrypoints so they always reset state and signal completion:

```python
self.on_working = True
try:
    self._perform_work()
except Exception:
    self.logging.emit(traceback_error(), True)
finally:
    self.on_working = False
    self.finished.emit()
```

Preparation errors additionally emit progress detail, set progress to 100, and close with reason 1. Preserve token-limit completion state from Task 3.

- [ ] **Step 5: Shut down dialog threads before completing `done()`**

For each owned worker thread:

```python
thread.quit()
thread.wait()
```

Call `QDialog.done()` after worker threads have stopped. Guard optional parent access before calling `raise_()`.

- [ ] **Step 6: Run thread and UI tests, then commit**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v250-threads-green.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- test_thread_lifecycle.py test_imports.py
git add advanced.py components/chatgpt.py components/engine.py setting.py tests/test_thread_lifecycle.py
git commit -m "fix: harden Qt worker lifecycles"
```

Expected: lifecycle and UI import tests pass; commit succeeds.

---

### Task 5: Move resumable caches to stable storage and migrate legacy data

**Files:**
- Modify: `lib/cache.py`
- Modify: `lib/config.py`
- Modify: `tests/lib/test_cache.py`
- Modify: `tests/lib/test_config.py`

**Interfaces:**
- Consumes: Task 1's content-based `TranslationCache.fresh` behavior.
- Produces: `default_cache_path()`, `discover_legacy_cache_roots()`, `_valid_cache_database()`, `_merge_cache_database()`, and `migrate_legacy_caches()`.

- [ ] **Step 1: Add failing stable-path and migration tests**

Cover these exact cases in `tests/lib/test_cache.py`:

```text
default path uses calibre.constants.cache_dir/plugins/ebook-translator
configured non-legacy path remains selected
legacy temp roots are discovered once without duplicates
valid source database copies atomically into an absent destination
non-empty destination translations are never overwritten
empty destination translations are filled from legacy data
corrupt and wrong-schema databases are skipped
migration leaves every source database in place
repeated migration produces the same destination state
```

Add `cache_migration_version: 0` to config defaults and assert it in `tests/lib/test_config.py`.

- [ ] **Step 2: Run migration tests and observe failure**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v250-migration-red.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- test_cache.py test_config.py
```

Expected: FAIL because the stable-path and migration functions do not exist.

- [ ] **Step 3: Implement the stable default path**

```python
def default_cache_path():
    from calibre.constants import cache_dir
    path = os.path.join(cache_dir(), 'plugins', 'ebook-translator')
    os.makedirs(path, exist_ok=True)
    return path
```

Recognize `com.bookfere.Calibre.EbookTranslator` as the legacy temp-directory name.

- [ ] **Step 4: Validate source databases read-only**

Open sources with SQLite URI mode `ro`, require `PRAGMA quick_check == 'ok'`, require `cache` and `info` tables, and verify the columns used by `TranslationCache`. Return `False` on `OSError` or `sqlite3.DatabaseError`.

- [ ] **Step 5: Merge translations non-destructively**

For an absent destination, copy to `<destination>.migrating` and use `os.replace()` only after copying succeeds. For an existing valid destination, insert missing rows and update only blank translations:

```sql
UPDATE cache
SET translation=?, engine_name=?, target_lang=?
WHERE (id=? OR md5=?)
  AND (translation IS NULL OR TRIM(translation)='')
```

Use a transaction, rollback on failure, close both connections, and never remove the source.

- [ ] **Step 6: Make migration versioned and idempotent**

`custom_cache_path()` must run discovery/migration only while
`cache_migration_version < 1`, then save both the stable path and version 1.
If a user-configured path exists and is not the legacy temp-directory shape,
continue using it without moving data.

- [ ] **Step 7: Run tests and commit**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v250-migration-green.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- test_cache.py test_config.py
git add lib/cache.py lib/config.py tests/lib/test_cache.py tests/lib/test_config.py
git commit -m "feat: persist and migrate resumable caches"
```

Expected: cache and config tests pass, including Task 1's small-cache regression.

---

### Task 6: Prevent default prompts from completing partial personal names

**Files:**
- Modify: `engines/genai.py`
- Modify: `engines/openai.py`
- Modify: `engines/anthropic.py`
- Modify: `engines/google.py`
- Modify: `tests/lib/test_engine.py`

**Interfaces:**
- Consumes: provider default prompts.
- Produces: shared `GenAI.literal_person_name_rule` appended only to built-in default prompts.

- [ ] **Step 1: Add failing prompt tests**

```python
PERSON_NAME_RULE = (
    'Translate personal names using only the name components explicitly '
    'present in the source. Never infer, expand, or complete a missing given '
    'name or family name from context, prior knowledge, or the identity of a '
    'known person. If the source contains only a family name or only a given '
    'name, preserve that same scope in the translation.')

def test_default_ai_prompts_preserve_partial_person_names(self):
    for engine in (ChatgptTranslate, ClaudeTranslate, GeminiTranslate):
        with self.subTest(engine=engine.name):
            self.assertIn(PERSON_NAME_RULE, engine.prompt)
```

Also set a custom prompt for each engine and assert `engine().prompt` remains exactly the custom value.

- [ ] **Step 2: Run prompt tests and observe failure**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v250-names-red.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- test_engine.py test_default_ai_prompts_preserve_partial_person_names test_custom_ai_prompts_remain_unchanged
```

Expected: default-prompt test fails because the rule is absent; custom-prompt assertions pass.

- [ ] **Step 3: Define one shared rule and append it to three defaults**

In `GenAI`:

```python
literal_person_name_rule = (
    'Translate personal names using only the name components explicitly '
    'present in the source. Never infer, expand, or complete a missing given '
    'name or family name from context, prior knowledge, or the identity of a '
    'known person. If the source contains only a family name or only a given '
    'name, preserve that same scope in the translation. ')
```

Append `GenAI.literal_person_name_rule` when defining each built-in provider's class-level default prompt. Do not append it inside `__init__`; `config.get('prompt', self.prompt)` must continue to preserve user custom prompts byte-for-byte after trimming behavior already present in Settings.

- [ ] **Step 4: Run tests and commit**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v250-names-green.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py -- test_engine.py test_default_ai_prompts_preserve_partial_person_names test_custom_ai_prompts_remain_unchanged
git add engines/genai.py engines/openai.py engines/anthropic.py engines/google.py tests/lib/test_engine.py
git commit -m "feat: preserve partial personal names in default prompts"
```

Expected: both prompt tests pass.

---

### Task 7: Add public fork metadata, versioning, and deterministic artifacts

**Files:**
- Modify: `__init__.py`
- Modify: `README.md`
- Modify: `CHANGELOG.md`
- Modify: `.github/workflows/stable-release.yml`

**Interfaces:**
- Consumes: integrated and tested plugin behavior from Tasks 1 through 6.
- Produces: plugin version v2.5.0, public maintenance notice, release notes source, ZIP, and SHA-256 artifact.

- [ ] **Step 1: Set the plugin version**

```python
version = (2, 5, 0)
```

Do not change `name`, `identifier`, or `actual_plugin`.

- [ ] **Step 2: Add the README maintenance notice**

Place this notice before the existing project introduction:

```markdown
> **Community-maintained fork**
>
> This repository publishes an unofficial, community-maintained build of
> [bookfere/Ebook-Translator-Calibre-Plugin](https://github.com/bookfere/Ebook-Translator-Calibre-Plugin).
> It preserves the original plugin identifier, so installing this build
> replaces an existing Ebook Translator installation rather than adding a
> second plugin. Community builds are maintained by
> [@yangguo](https://github.com/yangguo) and updated from this repository's
> Releases.
```

Add a short maintenance section linking upstream, the community issue tracker, and the Releases page. Preserve all original credits and donation links.

- [ ] **Step 3: Add a complete v2.5.0 changelog entry**

The entry must list fallback engines, token tracking/soft limits, cache recovery and migration, Qt lifecycle hardening, model-discovery UX, and literal personal-name prompts. Include the stable-cache migration behavior and state that legacy files are retained.

- [ ] **Step 4: Make the release workflow archive the exact tag and emit a checksum**

Change the checkout from the hard-coded `master` branch to the triggering Git
reference:

```yaml
- name: Checkout
  uses: actions/checkout@v4
  with:
    ref: ${{ github.ref }}
```

Then archive the checked-out tag commit:

```yaml
- name: Build
  run: |
    file_name=Ebook-Translator-Calibre-Plugin_${{ github.ref_name }}.zip
    git archive --format=zip --output="$file_name" HEAD
    sha256sum "$file_name" > "$file_name.sha256"
```

Publish both artifacts:

```yaml
files: |
  '*.zip'
  '*.zip.sha256'
```

- [ ] **Step 5: Validate metadata and commit**

```bash
git diff --check
git add __init__.py README.md CHANGELOG.md .github/workflows/stable-release.yml
git commit -m "chore: prepare community v2.5.0 release"
```

Expected: commit succeeds with no whitespace errors.

---

### Task 8: Run release-candidate verification and independent review

**Files:**
- Verify: entire repository
- Create outside repository: release candidate ZIP and checksum

**Interfaces:**
- Consumes: complete v2.5.0 candidate.
- Produces: reproducible test evidence and a reviewed release candidate commit.

- [ ] **Step 1: Compile translation resources and check the diff**

```bash
/opt/homebrew/bin/msgfmt --check -o translations/zh_CN.mo translations/zh_CN.po
/opt/homebrew/bin/msgfmt --check -o /dev/null translations/message.pot
git diff --check origin/master...HEAD
```

Expected: exit code 0; only existing template-header warnings are acceptable.

- [ ] **Step 2: Run the full suite from a fresh isolated install**

```bash
task_cfg=$(mktemp -d /tmp/ebook-v250-full.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-customize -b "$PWD" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$task_cfg" calibre-debug -e test.py
```

Expected: every discovered test passes with zero failures or errors.

- [ ] **Step 3: Build and checksum the exact candidate commit**

```bash
artifact_dir=$(mktemp -d /tmp/ebook-v250-artifact.XXXXXX)
git archive --format=zip --output="$artifact_dir/Ebook-Translator-Calibre-Plugin_v2.5.0.zip" HEAD
shasum -a 256 "$artifact_dir/Ebook-Translator-Calibre-Plugin_v2.5.0.zip" > "$artifact_dir/Ebook-Translator-Calibre-Plugin_v2.5.0.zip.sha256"
```

Expected: both files exist and the checksum verifies with `shasum -a 256 -c`.

- [ ] **Step 4: Install the ZIP and rerun the full suite**

```bash
zip_cfg=$(mktemp -d /tmp/ebook-v250-zip.XXXXXX)
CALIBRE_CONFIG_DIRECTORY="$zip_cfg" calibre-customize -a "$artifact_dir/Ebook-Translator-Calibre-Plugin_v2.5.0.zip" >/dev/null
CALIBRE_CONFIG_DIRECTORY="$zip_cfg" calibre-debug -e test.py
```

Expected: the exact ZIP installs and the full suite passes.

- [ ] **Step 5: Request independent defect-first review**

Review `origin/master...HEAD` against the confirmed design, emphasizing fallback/token interaction, queue stopping, cache migration safety, Qt shutdown, release identity, and artifact provenance. Resolve every Critical or Important finding, then repeat Steps 1 through 4 after the last code change.

---

### Task 9: Publish the maintained branch and v2.5.0 release

**Files:**
- Remote branches: `fork/upstream-master`, `fork/codex/community-v2.5.0`, `fork/master`
- Git tag: `v2.5.0`
- GitHub Release: `v2.5.0`

**Interfaces:**
- Consumes: reviewed release candidate and artifact evidence from Task 8.
- Produces: public community-maintained fork and downloadable release.

- [ ] **Step 1: Publish the untouched upstream reference**

```bash
git push fork origin/master:refs/heads/upstream-master
```

Expected: public `upstream-master` points exactly to `2232a7932ad51060611ae485c7d3fd17016dbef0`.

- [ ] **Step 2: Push the integration branch**

```bash
git -c http.version=HTTP/1.1 push -u fork codex/community-v2.5.0
```

Expected: local and remote branch SHAs match.

- [ ] **Step 3: Open a ready pull request inside the fork**

Create a non-draft PR in `yangguo/Ebook-Translator-Calibre-Plugin` from `codex/community-v2.5.0` to `master`. The description must cover integrated functionality, upstream baseline, cache safety, plugin replacement behavior, exact test count, ZIP installation validation, and independent review.

- [ ] **Step 4: Wait for GitHub Actions and merge**

```bash
gh pr checks --repo yangguo/Ebook-Translator-Calibre-Plugin --watch <PR_NUMBER>
gh pr merge --repo yangguo/Ebook-Translator-Calibre-Plugin <PR_NUMBER> --merge --delete-branch=false
```

Expected: all required checks pass and fork `master` contains the reviewed integration commits.

- [ ] **Step 5: Tag the exact merged release commit**

```bash
git fetch fork master
git tag -a v2.5.0 fork/master -m "Ebook Translator Community v2.5.0"
git push fork v2.5.0
```

Expected: tag target equals the tested merge commit; the stable-release workflow starts.

- [ ] **Step 6: Verify the public release artifacts**

```bash
gh run watch --repo yangguo/Ebook-Translator-Calibre-Plugin
gh release view v2.5.0 --repo yangguo/Ebook-Translator-Calibre-Plugin --json url,assets,isDraft,isPrerelease
```

Expected: release is public, not draft, not prerelease, and includes one ZIP plus its `.sha256` file.

- [ ] **Step 7: Verify repository presentation and handoff**

Confirm GitHub shows `master` as default, README starts with the community-maintenance notice, `upstream-master` exists, Releases exposes v2.5.0, and #591 through #594 remain open and unchanged against the upstream repository. Report the release URL, checksum, tested Calibre version, test count, and installation behavior to the user.
