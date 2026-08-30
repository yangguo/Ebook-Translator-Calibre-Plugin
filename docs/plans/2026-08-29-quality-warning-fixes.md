# Quality Warning Fixes Implementation Plan

> **For Codex:** REQUIRED SUB-SKILL: Use `superpowers:executing-plans` to implement this plan task-by-task.

**Goal:** Reduce false translation-quality warnings for equivalent dates and numeric scales, while routing the observed `User Safety: safe` provider response through the configured fallback engine without masking real URL or magnitude changes.

**Architecture:** Keep quality validation conservative. First compare literal numeric multisets, then accept a second comparison only when explicit English/CJK scale markers reduce both sides to identical decimal values. Retain generic URL-plus-CJK endings as warnings, but recognize the complete zlibrary download boilerplate where source context proves that `下载` is prose. Skip unchanged-output warnings only for CJK-dominant source text, reject the exact provider safety sentinel on every translation path, and bump the quality pipeline version when stored warning semantics change.

**Tech Stack:** Python 3, Calibre plugin test runner, `unittest`.

### Task 1: Lock the regressions down with tests

**Files:**
- Modify: `tests/lib/test_quality.py`
- Modify: `tests/lib/test_translation.py`

**Step 1: Write failing quality-validator tests.**

Cover an English date such as `Aug 27th 2026` versus `2026年8月27日`, a modal `May` that must not become a calendar month, and URL-plus-CJK endings that must remain warnings without source link-boundary metadata.

**Step 2: Run the focused quality tests.**

Run: `CALIBRE_OVERRIDE_LANG=en QT_QPA_PLATFORM=offscreen calibre-debug test.py tests/lib/test_quality.py`

Expected: the new date and URL-boundary tests fail against the current implementation.

**Step 3: Write a failing fallback test.**

Make primary, fallback, and no-fallback paths handle exactly `User Safety: safe` as a rejection without requiring a user-supplied keyword.

**Step 4: Run the focused translation tests.**

Run: `CALIBRE_OVERRIDE_LANG=en QT_QPA_PLATFORM=offscreen calibre-debug test.py tests/lib/test_translation.py`

Expected: the new safety-sentinel test fails before implementation.

### Task 2: Implement only the observed, safe equivalences

**Files:**
- Modify: `lib/quality.py`
- Modify: `lib/translation.py`
- Modify: `lib/fingerprint.py`

**Step 1: Add calendar-month normalization.**

Parse only unambiguous English month names and standard abbreviations, including an optional trailing period, and add their numeric values to the source number multiset. Do not normalize ordinary written numbers such as `one` or `hundred`.

**Step 2: Preserve ambiguous URL-plus-CJK warnings.**

Do not guess where a URL ends when only plain text is available: a suffix such as `下载` can be prose or a valid Unicode path segment. Preserve these warnings until the extraction pipeline supplies source link-boundary metadata.

**Step 3: Recognize the provider safety sentinel on every path.**

Treat an exact, whitespace-insensitive `User Safety: safe` response as a `TranslationRejected` condition, including no-fallback, fallback, and repair paths. Do not turn arbitrary text containing those words into a rejection.

**Step 4: Invalidate stale quality caches.**

Increment `QUALITY_PIPELINE_VERSION`; it participates in cache identity and ensures existing warning records are not presented as results from the repaired pipeline.

### Task 3: Verify the implementation and runtime artifact

**Files:**
- Verify: `tests/lib/test_quality.py`
- Verify: `tests/lib/test_translation.py`
- Verify: `test.py`

**Step 1: Run targeted tests after the implementation.**

Run: `CALIBRE_OVERRIDE_LANG=en QT_QPA_PLATFORM=offscreen calibre-debug test.py tests/lib/test_quality.py tests/lib/test_translation.py`

Expected: all targeted tests pass.

**Step 2: Build and run the full Calibre suite.**

Run: `calibre-customize -b .` followed by `CALIBRE_OVERRIDE_LANG=en QT_QPA_PLATFORM=offscreen calibre-debug test.py`.

Expected: the installed archive contains the changed modules and the full suite passes.

**Step 3: Verify scope.**

Inspect `git diff --check`, the focused diff, the installed plugin version and hashes. Leave the changes uncommitted unless the user explicitly requests a commit.

### Task 4: Normalize explicit numeric scales without hiding magnitude errors

**Files:**
- Modify: `tests/lib/test_quality.py`
- Modify: `lib/quality.py`

**Step 1: Write failing scaled-number tests.**

Cover `$17bn` versus `170亿美元`, `500,000` versus `50万`, and `6.3m tonnes` versus `630万吨`. Require an incorrect magnitude and physical `2m tall` versus `200万米高` to remain warnings.

**Step 2: Run the focused quality tests and verify RED.**

Run: `CALIBRE_OVERRIDE_LANG=en QT_QPA_PLATFORM=offscreen calibre-debug test.py test_quality.py`

Expected: equivalent scaled-number cases fail with `number_mismatch`.

**Step 3: Add a second, alternative scaled comparison.**

Keep the current literal comparison first. Only when it fails, parse explicit English and CJK scale markers with exact decimal arithmetic and suppress the warning when the complete scaled counters match. Treat physical `m` contexts as metres, not millions.

**Step 4: Run the focused quality tests and verify GREEN.**

Run the focused quality tests again and require all cases to pass.

### Task 5: Recognize proven boilerplate and CJK-dominant unchanged text

**Files:**
- Modify: `tests/lib/test_quality.py`
- Modify: `lib/quality.py`

**Step 1: Write failing boundary tests.**

Require the complete `This article was downloaded by zlibrary from <URL>` template translated with terminal `下载` to compare cleanly. Preserve warnings for generic URL suffixes and changed paths. Require CJK-dominant unchanged content to compare cleanly while unchanged English remains a warning.

**Step 2: Run the focused tests and verify RED.**

Expected: the zlibrary and CJK-dominant cases fail before implementation.

**Step 3: Implement narrowly scoped recognition.**

Use full source-template context plus the exact source URL before treating terminal `下载` as prose. Count ASCII letters and CJK ideographs and suppress unchanged-output only when CJK is at least as prevalent.

**Step 4: Run the focused tests and verify GREEN.**

Require all quality tests, including generic Unicode URL-path protections, to pass.

### Task 6: Invalidate stored warning semantics and revalidate the observed cache

**Files:**
- Modify: `lib/fingerprint.py`
- Modify: `tests/lib/test_fingerprint.py`

**Step 1: Write a failing pipeline-version assertion.**

Require the quality pipeline version to be `4`.

**Step 2: Bump the pipeline version and run focused tests.**

Build the plugin before Calibre tests so the installed archive is authoritative.

**Step 3: Run the full Calibre suite.**

Run: `CALIBRE_OVERRIDE_LANG=en QT_QPA_PLATFORM=offscreen calibre-debug test.py`

Expected: all tests pass.

**Step 4: Recompute the latest v3 cache read-only with the v4 validator.**

Report exact old/new warning counts and verify that no new warnings appear. Rebuild/install the plugin and compare installed archive hashes with source.

### Task 7: Reduce context-free numeric warnings with semantic equivalence

**Files:**
- Modify: `lib/quality.py`
- Modify: `lib/fingerprint.py`
- Modify: `tests/lib/test_quality.py`
- Modify: `tests/lib/test_fingerprint.py`

**Step 1: Write grouped failing equivalence and counterexample tests.**

Cover shared range suffixes, decades, English written numbers, constrained CJK numerals, exchange-rate ratios, anaphoric years, `covid-19`, discount notation, and exponent notation. Pair every relaxation with a changed-value case that must still produce `number_mismatch`.

**Step 2: Run the focused tests and verify RED.**

Run: `calibre-customize -b .` followed by `CALIBRE_OVERRIDE_LANG=en QT_QPA_PLATFORM=offscreen calibre-debug test.py test_quality.py test_fingerprint.py`.

Expected: new equivalence cases and the pipeline-v5 assertion fail before implementation; negative cases continue to pass.

**Step 3: Implement contextual semantic normalization.**

Keep literal/scaled counters as the first gate. On mismatch, expand only proven shared suffixes, remove paired decade/date representations, reconcile English written-number and constrained CJK-number candidates only against an existing unmatched value, and recognize narrow paired patterns for currency ratios, repeated anaphoric years, discounts, `covid-19`, and exponent notation. Never hard-code paragraph IDs.

**Step 4: Bump the pipeline version and verify GREEN.**

Set `QUALITY_PIPELINE_VERSION` to `5`, rebuild the installed plugin, and require focused tests to pass.

**Step 5: Replay the observed cache read-only.**

Require exactly two remaining `unchanged_output` warnings, zero numeric warnings, and zero newly flagged paragraphs. Inspect any deviation before continuing.

**Step 6: Complete release-quality local verification.**

Run `git diff --check`, the full Calibre suite, a read-only code review, and installed-ZIP SHA-256 comparisons. Leave the worktree uncommitted and unpushed unless separately authorized.

**Step 7: Close semantic-review counterexamples.**

Treat a bare English `m` as metres unless currency, population, or an explicit
count noun proves the million sense. Parse digit-by-digit CJK years and the
`万亿` composite unit by value, deduplicate overlapping CJK candidates, and
limit exponent notation to canonical base 10 in a nearby
answers/universes/vacua landscape context. Pair each rule with a changed-value
test, then repeat the read-only cache replay and independent review.
