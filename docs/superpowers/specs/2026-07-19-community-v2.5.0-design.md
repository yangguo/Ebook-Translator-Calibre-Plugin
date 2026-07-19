# Community-maintained v2.5.0 release design

## Objective

Publish a public, community-maintained build of Ebook Translator from the
existing GitHub fork at `yangguo/Ebook-Translator-Calibre-Plugin`. The build
must remain a drop-in replacement for the upstream plugin, integrate all
completed local plugin work, and remain straightforward to synchronize with
future upstream changes.

## Repository and branch model

- Keep the existing repository name and GitHub fork relationship.
- Use the fork's `master` branch for the tested community-maintained build so
  the existing test, rolling-build, and stable-release workflows continue to
  operate on the public default branch.
- Publish an `upstream-master` branch that points to the unmodified upstream
  baseline. This provides an explicit synchronization reference after the
  fork's `master` begins to diverge.
- Build the release on `codex/community-v2.5.0`, review it through a pull
  request targeting the fork's `master`, and merge only after validation.
- Continue developing upstream contributions on independent feature branches.
  Existing upstream pull requests must not be rebased onto the community
  integration branch.

## Version and plugin identity

- Set the plugin version to `(2, 5, 0)` and publish the first release as
  `v2.5.0`.
- Preserve the plugin name and `ebook-translator` identifier. Installing the
  community build therefore upgrades or replaces the existing plugin instead
  of creating a second Calibre plugin.
- Preserve the GPLv3 license and original project attribution.
- Add a visible README notice that this is an unofficial community-maintained
  fork, link to the upstream project, identify the maintainer, and explain the
  replacement/upgrade behavior.
- Document that a later upstream version can replace the community build if a
  user installs it; community updates are obtained from this fork's Releases.

## Integrated functionality

The v2.5.0 codebase starts from the current clean upstream `master` and
integrates the reviewed final implementations represented by:

1. PR #591: preserve valid small completed translation caches.
2. PR #592: keep automatic model discovery failures non-blocking while still
   showing errors for explicit manual refreshes.
3. PR #593: configure independent primary and fallback engines; fall back on
   primary errors, empty results, or configured refusal phrases while treating
   fallback output as authoritative.
4. PR #594: count paid-engine input/output/total tokens, prefer provider usage
   metadata, estimate when unavailable, exclude free engines, and enforce a
   per-task soft token limit without producing partial background outputs.
5. Qt lifecycle hardening: give each dialog its own threads, shut them down
   deterministically, and restore worker state/signals after unexpected
   exceptions.
6. Stable cache and crash recovery: use Calibre's stable cache directory,
   validate and non-destructively migrate legacy databases, and preserve
   resumable paragraph state after a process crash.
7. Literal personal-name translation: extend the built-in OpenAI, Claude, and
   Gemini default prompts so omitted name components are never inferred or
   completed. User-supplied custom prompts remain unchanged.

Overlapping files must be reconciled from the final feature branches rather
than copied from the dirty original worktree, which contains earlier versions
of several implementations.

## Explicit exclusions

- Do not include `standalone/`; the maintained product is the Calibre plugin.
- Do not publish internal `docs/plans/` notes or unfinished experiments.
- Do not add pricing calculations, automatic API billing estimates, or a new
  plugin identifier.
- Do not merge unrelated open community pull requests from upstream.

## Cache migration safety

- The destination is Calibre's stable cache root under
  `plugins/ebook-translator` unless the user configured another valid path.
- Treat migration as versioned and idempotent.
- Validate SQLite integrity and required schema before reading a legacy file.
- Merge non-empty translations without overwriting newer non-empty destination
  translations.
- Never delete legacy databases automatically.
- Isolate a corrupt or unreadable database and continue processing other
  candidates; a migration failure must not prevent the plugin from starting.

## Release and installation

- Update `CHANGELOG.md` with the v2.5.0 changes and upgrade notes.
- Build the release ZIP from the exact `v2.5.0` tag, not from an implicit or
  moving branch reference.
- Publish the ZIP and a SHA-256 checksum in a public GitHub Release.
- Release notes must identify the upstream baseline, summarize included
  functionality, state that the build replaces the upstream plugin, and give
  Calibre installation/restart instructions.
- Keep the existing GitHub Actions test workflow and adjust the release
  workflow only as needed to guarantee that artifacts come from the tag.

## Validation gates

Before merging and releasing:

1. Install the plugin into a temporary `CALIBRE_CONFIG_DIRECTORY`.
2. Run the complete Calibre plugin test suite with zero failures.
3. Run focused tests for fallback behavior, provider token metadata, soft-limit
   success/error/streaming paths, cache migration, thread lifecycle, model
   discovery state, and literal personal-name prompts.
4. Import the Advanced Mode and Settings modules from the isolated plugin
   installation.
5. Compile and validate gettext catalogs with `msgfmt --check`.
6. Run `git diff --check` and inspect the complete integration diff.
7. Build the ZIP from the release candidate commit, install that exact ZIP in
   an isolated Calibre configuration, and rerun the full suite.
8. Obtain an independent defect-first review with no unresolved Critical or
   Important findings.

## Failure and rollback strategy

- Do not modify the user's currently installed plugin during build validation.
- Preserve the four upstream PR branches unchanged as independently reviewed
  recovery points.
- If integration validation fails, fix the integration branch rather than
  rewriting the feature branches.
- Do not publish or move the `v2.5.0` tag until the artifact produced from the
  candidate commit has passed installation and tests.
- If a published artifact is later found defective, mark the release notes,
  publish a corrected patch version, and retain the previous tag and artifact
  for traceability.
