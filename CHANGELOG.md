## v2.6.15

- Backport upstream fixes: detect letters in non-Latin metadata scripts
  (#610), remove the 50ms per-chunk delay in single-paragraph streaming
  translations (#607), replace the retired default Claude model with
  `claude-sonnet-4-6` (#624), write translated SRT subtitles as UTF-8
  (#595), decode Google `gcloud` output with `errors='replace'` (#598),
  and sort legacy glossary replacement terms longest-first (#627).

---

## v2.6.14

- Preserve HTTP `Retry-After` headers and safely decode error response
  bodies on failed requests; extend shared cross-worker cooldown backoff to
  transient 5xx gateway errors, timeouts, and disconnects across both
  primary translations and repairs, apply cooldown waits on all retry
  attempts, and stagger concurrent wakeups with jitter.
- Record concise, secret-redacted `error_detail` diagnostics on failed
  repair attempts, strip `[[TRANSLATION]]`/`[[/TRANSLATION]]` and bare
  `[[[...]]]` wrapper markers from repair responses, and preserve prior
  error logs during automatic failure retries in Advanced Mode.
- Instruct OpenAI-compatible engines to preserve `{{id_...}}` placeholders
  whenever present in input text, even when paragraph merging is disabled.
- Reduce `number_mismatch` false positives in quality validation (SI unit
  suffixes like `150kW`, year-to-percentage ranges like `in 2021 to 23%`,
  abbreviated/comma/prepositional month dates, expanded `m` million count
  suffixes and CJK classifiers, pre-1800 decades, English word percentages,
  compound word numbers, and singular currency units).

---

## v2.6.13

- Recover automatically when the translation cache database file or its
  directory is deleted or moved while Calibre is running (previously every
  write failed with "attempt to write a readonly database"). The cache is
  rebuilt from the open connection and the write is retried.
- Create missing parent directories recursively for the cache path.

---

## v2.6.12

- Cap default worker concurrency to 4 when `concurrency_limit` is 0 so
  request intervals and cancellation remain effective without stampeding
  API gateways.
- Preserve completed translations in `done_queue` on cancellation and fix
  the concurrent `stopped_early` race in `Handler`.
- Protect `abort_count` with a lock, scale the consecutive-error threshold
  by active worker concurrency, and add HTTP 429 / `Retry-After` exponential
  backoff with a shared cross-worker cooldown (also respected by structural
  and warning repairs).
- Narrow OpenAI `api_key_errors` from `quota` to `insufficient_quota` so
  transient 429 rate-limit messages retry instead of cancelling, and treat
  non-streaming `content: null` responses as retryable `UnexpectedResult`.

---

## v2.6.11

- Preserve repeated digits and underscores when polishing translations
  (upstream #596).
- Extract list items separately instead of merging entire lists into one
  paragraph (upstream #627).
- Bind batch settings to each row's own controls so changes to formats,
  languages, encodings and direction do not affect other rows (upstream #627).
- Omit illegal `xmlns:xmlns` declarations when creating translated elements
  and restoring reserved SVG fragments, preventing EPUB export failures.

---

## v2.6.10

- Support per-engine custom `extra_headers` for OpenAI-compatible endpoints
  (e.g. `x-opencode-session` required by opencode gateways), configurable in
  the engine settings UI without affecting other engines when unconfigured.
- Harden streamed translation parsing: tolerate SSE lines without a space
  after `data:`, and stop cleanly when the server closes the stream without
  an end marker instead of spinning on empty reads.
- Match API-key error codes as whole tokens so transient errors containing
  digits inside request IDs no longer trigger key rotation.
- Share the SOCKS5 socket patch across concurrent requests so the first
  finishing request no longer restores the socket while others connect.
- Skip sampling parameters for newer Claude models that reject them, and
  update default models for Gemini (`gemini-3.5-flash-lite`) and DeepSeek
  (`deepseek-v4-flash`, replacing the retired `deepseek-chat`).

---

## v2.6.9

- Preserve explicit provider content-filter and refusal errors through the
  engine request layer so the configured fallback engine is used after the
  primary engine refuses a passage.
- Add regression coverage for non-streaming OpenAI-compatible responses and
  the complete primary-to-fallback translation path.

---

## v2.6.8

- Reduce review-only translation warnings through conservative semantic
  comparison of equivalent numeric forms, including units, ranges, dates,
  number words, and bounded CJK representations.
- Preserve real mismatches by treating ambiguous bare `m` as metres, requiring
  local context for million and exponent notation, and failing closed on
  unsupported CJK large-number forms.
- Reject provider safety-sentinel responses consistently across fresh,
  streamed, fallback, and cached translations.

---

## v2.6.7

- Add bounded automatic retries for URL and number quality warnings, keeping
  glossary terminology context for both structural and warning repairs.
- Reduce false review warnings from CJK numeric formatting and URL wrappers,
  without hiding unwrapped terminal URL characters; align cache diagnostics
  with the current quality-pipeline version.
- Sanitize malformed repair markers before writing or reusing translations.

---

## v2.6.6

- Sync the Microsoft Edge (Free) engine with upstream: switch to the
  `edge.microsoft.com/translate/translatetext` endpoint, which no longer
  requires JWT authorization (upstream `d56b4d4`, fixes #601).

---

## v2.6.5

Fork release with the following fixes and improvements:

- Restrict fallback-engine switching to explicit refusals, empty responses,
  and content-filter results; transient API failures remain on the primary
  retry path.
- Add translation-quality checks, `Needs Review` and `Quality` filtering,
  and conservative structural repair for placeholders and merged segments.
- Prevent structural-repair response markers such as
  `[[[TRANSLATION]]]` from leaking into new or cached translations.
- Fix output quality checks to initialize the selected engine instance with
  the current source and target languages.
- Release the community fork as version 2.6.5.

---

## v2.6.0

- Added secret-free cache fingerprints and non-destructive, read-only legacy-cache import.
- Added deterministic translation-quality checks and the Advanced-mode Needs Review queue.
- Added conservative structural repair: accepted only when all blocking findings disappear; repair can use additional tokens.
- Added exact, inflectable, and preferred glossary modes with TSV support.

---

## v2.5.1

Fixed automatic GenAI model discovery for OpenAI-compatible custom endpoints.
When a custom endpoint is configured, opening the translation settings no
longer sends an automatic request to `/v1/models`; users can still refresh the
model list manually when their provider supports that endpoint.

---

## v2.5.0

Added features and fixed bugs as follows:

1. feat: Add fallback translation engines so eligible requests can continue when a primary engine fails.
2. feat: Track token usage and support configurable soft limits for supported engines.
3. fix: Recover interrupted caches and migrate stable cache data; legacy cache files are retained during migration.
4. fix: Harden Qt worker and window lifecycle handling to prevent stale callbacks and shutdown errors.
5. feat: Improve model-discovery UX with clearer loading, failure, and manual retry states.
6. fix: Preserve literal personal names in the default translation prompts.

This community release is based on upstream commit `2232a7932ad51060611ae485c7d3fd17016dbef0`.
It keeps the same plugin identifier, so installing it upgrades or replaces an
existing Ebook Translator installation and does not install a second plugin.

To install, open Calibre's **Preferences → Plugins → Load plugin from file**,
select the downloaded ZIP, confirm the installation, and restart Calibre.

---

## v2.4.1

Added features and fixed bugs as follows:

1. feat: Add line numbers and synced scrolling in review editor.
2. feat: Add Persian language support for Gemini.
3. feat: Improve the clarity of the model fetching alert.
4. fix: Fix the bug that caused incorrect configuration migration.
5. fix: Fix a bug that prevents converting PNG and SRT files.
6. All Bug fixes and feature enhancements. (aefc9c1...75804a4)

---

## v2.4.0

Added features and fixed bugs as follows:

1. feat: Automatically retrieve available GenAI models.
2. feat: Add a new version of the Google Translate API to the engines.
3. feat: Add ChatGPT batch translation feature.
4. feat: Add DeepSeek to the built-in engines. Credit to @jcodingSpace.
5. feat: Change the Gemini API version to v1beta.
6. feat: Remove all Python 2.x-compatible and PyQt5-compatible code.
7. feat: Store the plugin's window settings in the Calibre plugin folder.
8. feat: Improve prompts for various GenAI models. Credit to @seidnerj.
9. feat: Update Spanish UI translation. Credit to @Dunhill69.
10. feat: Support Gemini Flash. Credit to @Kentoseth.
11. feat: Update supported languages for the Google Translate engine.
12. feat: Update supported languages for DeepL.
13. fix: Fix an XML namespace bug that was preventing ebook output.
14. fix: Fix an issue with line-break paragraph translation.
15. fix: Restore special characters in Google Translate ADC results.
16. Other Bug fixes and feature enhancements. (c4808c7...d2583ba)

---

## v2.3.5

Added features and fixed bugs as follows:

1. feat: Added the option to enable/disable metadata translation.
2. feat: Updated Turkish translation. Credit to @DogancanYr
3. fix: Fixed the bug that caused output failure due to the lack of namespaces.
4. fix: Fixed the bug that prevented retry failure translation.
5. fix: Fixed the saved config display bug for the custom engine.

---

## v2.3.4

Added features and fixed bugs as follows:

1. feat: Added filtering feature to Advanced mode.
2. feat: Supports reserving elements using CSS selectors.
3. feat: Supports setting priority elements for extraction.
4. feat: Added translation status indicator. Credit to @Andy-AO.
5. feat: Added non-aligned items counter in Advanced mode. Credit to @Andy-AO.
6. feat: Marks failed translations with red color.
7. feat: Shows last modification time for caches on cache manager.
8. feat: Supports disabling and auto-hiding notifications.
9. feat: Added keyboard shortcut and mnemonics features.
10. feat: Allows users to choose the text direction for translation.
11. feat: Separated translation progress from conversion progress.
12. fix: Fixed bug preventing setting original text color.
13. fix: Fixed bug when adding translation for line breaks.
14. fix: Fixed bug causing error when deleting rows.
15. fix: Properly shows item status after saving edits.

---

## v2.3.3

Added features and fixed bugs as follows:

1. feat: Added Claude as a translation engine. #232
2. feat: Optimized adding translation feature. #244
3. feat: Added Turkish UI translation. Credit to @DogancanYr
4. feat: Show details while extracting the content of an ebook.
5. feat: Support choosing encoding when translating plain text.
6. fix: Fixed the bug causing output errors on Windows. #242
7. fix: Fixed the bug preventing cache deletion on Windows. #246

---

## v2.3.2

Fixed bugs as follows:

1. Fixed the bug preventing output when file lacks metadata. #234, #233
2. Fixed the bug in processing srt/pgn formats in lower versions of Calibre.
3. Fixed the bug causing disorderly translation when translating ebooks partially.

---

## v2.3.1

Fixed bugs as follows:

1. Fixed the bug to be compatible with lower versions of Calibre.
2. Fixed the freezing issue when using the cache with multiple threads.

---

## v2.3.0

Added features:

1. Added new translation engine of Google Gemini Pro.
2. Added support for SubRip Text (.srt) translation. #162
3. Added support for Portable Game Notation (.pgn) translation. #207
4. Added support for side-by-side translation position. Credit to @tiropictor
5. Added customization for changing the original color.
6. Added feature to translate ebook metadata. #216
7. Added a new UI language for French. Credit to @miiPoP
8. Added a new UI language for Portuguese. Credit to Marcelo Duarte
9. Added the context menu to cache manager for deleting caches.
10. Added support for specifying a custom model for ChatGPT. #167
11. Added support to count item and character in Advanced mode. #130

Enhanced features:

1. Supported to restore user-adjusted geometry and size for the Setting window.
2. Changed the separator to dual-newline for the "Merge to Translate" feature.
3. Removed all potential non-printable characters that interfere translation. #189
4. Highlighted inconsistency between the original and translation lines. #82
5. Enabled Google(Free) to handle the long content that exceeds length limit.


Fixed bugs:

1. Fixed bugs that caused deadlock freezes. #170, #182, #186
2. Fixed the bug of removing all subjects from the metadata. #171
3. Fixed malformed request bug in custom engine. #189

Check all the bug fixes and feature enhancements: 682f73f...a871b7a

---

## v2.2.0

Fixed bugs and added features:

1. feat: Added the ability to translate the TOC in the NCX file. #96, #105
2. feat: Added feature to preserve all attributes from the original element. #104
3. fix: Resolved the conflict on saving the engine settings.
4. fix: Enhanced the feature of processing headings as other priority elements. #128
5. fix: Fixed the bug preventing proxy access from the OS. #129
6. fix: Added a user agent to the request header of ChatGPT. #133
7. Other bug fixing and feature enhancement. cb764a4...8b39d86

---

## v2.1.4

Fixed bugs and added feature:

1. Fixed the bug that caused malformed requests due to language variants.
2. Fixed the bug that caused unexpected termination of the translation process.
3. Added the cache status indicator for the advanced mode.

---

## v2.1.3

Fixed bugs as follows:

1. Fixed BOM-caused glossary's first word bug. #67
2. Fixed a bug that prevented cache removal and deletion. #90
3. Fixed a bug that prevented the proper storage of translated ebooks. #106
4. Fixed an asyncio-related bug that was crashing the translation process. #110
5. Removed special characters from translation. #112
6. Fixed the bug where the queue couldn't get the event loop. #115
7. Fixed the bug where settings could not be displayed properly. #116
8. Speed up cache storage on windows.

---

## v2.1.2

Enhanced features and fixed bugs:

1. Terminate translation if error occurs in batch mode.
2. Keep hyperlinks when choosing translation position as "Add without original."
3. Fixed a cache-related bug that caused the plugin to crash.
4. Fixed a bug that prevented the restoration of words in the glossary.

---

## v2.1.1

1. Fixed the bug that caused the saving of setting to not work.

---

## v2.1.0

Added/enhanced features and fixed bugs as follows:

1. Optimized concurrency to speed up the translation process.
2. Added the concurrency feature for lower versions of Calibre.
3. Added Cache Manager for cache management (moving/deleting cache).
4. Optimized the glossary feature to be compatible with multiple platforms.
5. Fixed the bug that was unable to parse DeepL responses.
6. Other bug fixing and feature enhancement. 969659e...deac58c

---

## v2.0.3

Fixed bugs and improved features as follows:

1. Changed the setting of HTTP Request from general to engine-specific.
2. Modified the Request Interval from a random value to a fixed value.
3. Fixed the bug that was unable to disable translation logging.
4. Fixed the bug that special characters in ebook titles caused an output error.
5. Fixed the bug in the restoration of the default endpoint for ChatGPT.
6. Fixed the bug that caused conversion interrupts due to invalid escapes.
7. Fixed the bug that caused subsequent jobs to fail after a failed job.
8. Changed the model names for Azure ChatGPT.

---

## v2.0.2

Fixed bugs, improved, and added features as follows:

1. Added Microsoft Edge Translator to built-in engines. PR by @wanghaosjtu
2. Added support to set Target Language and subjects for ebook metadata.
3. Optimized the performance of filtering elements.
4. Fixed the bug that cannot save custom engine data properly.
5. Removed ignored paragraphs during merge translation.

---


## v2.0.1

Optimized features and fixed bugs as follows:

1. Fixed the bug that could not split the translation by ID properly.
2. Fixed the bug that could not handle incomplete read of the stream response.
3. Fixed the bug where the auto-switch API Keys feature did not work properly.
4. Fixed the bug where the original was not removed when turned on "translation only".
5. Fixed the bug that could not remove the Ruby Fallback Parenthesis element.
6. Fixed the bug where translation engines were breaking the glossary markup.
7. Fixed the bug that could not filter out empty content.
8. Optimized the cache and glossary features.

---

## v2.0.0

Added/improved features and fixed bugs:

1. Added "Advanced Mode" for translation fine-grain control. resolved #18, resolved #24
2. Added more options such as endpoint/sampling/model to ChatGPT. resolved #34, resolved #46
3. Supported multiple API keys for all built-in translation engines. resolved #37
4. Added "Ignore Element" feature for excluding unneeded elements. resolved #41
5. Enhanced cache feature to include more information for reviewing. resolved #42
6. Added preferred input/output formats and preferred source language options. resolved #44
7. Added Azure ChatGPT to built-in translation engines. resolved #49
8. Added "Preferred Mode" for clicking icon button in general settings.
9. Added "Timeout" option to "HTTP Request" setting.
10. Optimized ChatGPT prompt for more accurate translating.
11. Fixed the bug that cannot filter paragraphs properly. fixed #41, fixed #45
12. Optimized user experiences, improved features and fix bugs.

---

## v1.3.8

Fixed the following bugs:

1. Fixed the bug that prevented the storage of "Ignore Paragraph" rules.
2. Fixed the bug that caused paragraph translations to be skipped or ignored.
3. Fixed the bug that caused translation interruptions while handling certain content. fixed #40

---

## v1.3.7

Added and improved features as follows:

1. Supported concurrent requests (only for Calibre 5.0 or higher).
2. Added filter scope options to the "Ignore Paragraph" feature.
3. Supported to ignore the translation of pre/code elements.

---

## v1.3.6

Improved functionality and fixed bugs:

1. Removed the old approach for extracting elements to avoid missing translate.
2. Limited the length of filenames to 200 characters to prevent storage errors.
3. Fixed bug when updating plugin to latest version from lower version.
4. Made the plugin compatible with lower versions of Calibre.

---

## v1.3.5

Improved functionality and added test suites:

1. "Merge to Translate" was allowed in the custom translation engine.
2. Optimized "Merge to Translate" for ChatGPT and the custom translator.
3. Added some test cases for key functionality like elements extraction.

---

## v1.3.4

1. Fixed the bug that ChatGPT couldn't retain marks on "Merge to Translate".

---

## v1.3.3

Added features and fixed bug as follows:

1. Added new translation engines: Google (Basic), Google (Advanced).
2. Changed request method to GET for Google (Free) due to "Too Many Requests" error.
3. Added retry timestamp in translation log.

---

## v1.3.2

Fixed the following bugs:

1. Bug that affected plugin usability when handling images.
2. Bug that caused the engine setting to display an incorrect name.
3. Bug that prevented inputting URI scheme into the proxy host.

---

## v1.3.1

1. Remove the restriction on inputting key for Baidu.

---

## v1.3.0

Added the following new features and enhanced functionality:

1. Added "Merge to Translate (Beta)" feature.
2. Supported to set preferred target language.
3. Supported to use glossary file to define precise translation.
4. Added public version of DeepL translation engine.
5. Added server-sent events support for ChatGPT.

---

## v1.2.2

1. Optimized the feature of custom translation engine.

---

## v1.2.1

1. Fixed the bug that caused DeepL to not work properly. fixed #16

---

## v1.2.0

Added the following features:

1. Added custom translation engine feature. resolved #6, resolved #13
2. Added translation engine testing feature.
3. Added the display of usage information for some translation engine. resolved #8

---

## 1.1.0

Added/improved features and fixed bugs:

1. Supported to customize translation text position and delete original content. resolved #7
2. Supported to exclude original content by keyword and regular expression. resolved #2
3. Added Baidu and Youdao translation engines. resolved #3
4. Changed to save translated ebooks as a new book in Calibre library.
5. Supported to customize the color of translation text.
6. Supported to customize ChatGPT prompt word. resolved #4
7. Ignored to translate phonetic symbols (e.g. Japanese). fixed #3
8. Added Spanish as supported interface language. resolved #5
9. Added diagnosis information to log.
10. Added "lang" attribute at translation element.
11. Fixed plugin icon disappearance when changing Calibre interface language.
12. Improved the functionality to extract original text.

---

## v1.0.2

1. Resolved translation loss during mobi to mobi conversion.
2. Optimized the attempt intervals for failed requests.
3. Changed output file extension from uppercase to lowercase.

---

## v1.0.1

Fixed the bug on clicking YES to open ebook on finish notification.

---

## v1.0.0

First release.
