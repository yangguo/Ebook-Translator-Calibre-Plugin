__English__ · [简体中文](README.zh-CN.md)

---

> **Community-maintained fork**
>
> This repository publishes an unofficial, community-maintained build of
> [bookfere/Ebook-Translator-Calibre-Plugin](https://github.com/bookfere/Ebook-Translator-Calibre-Plugin).
> It preserves the original plugin identifier, so installing this build
> replaces an existing Ebook Translator installation rather than adding a
> second plugin. Community builds are maintained by
> [@yangguo](https://github.com/yangguo) and updated from this repository's
> Releases.

# Ebook Translator (a Calibre plugin)

![Ebook Translator Calibre Plugin](images/logo.png)

A Calibre plugin to translate ebook into a specified language.

## Translation quality (v2.6)

The plugin checks empty output, placeholders, segment count, URLs, numbers,
unchanged output, unusual length, and repeated output. Blocking findings enter
**Needs Review**; warnings allow output after confirmation. Structural repair is
optional, may use up to two extra model calls, and is accepted only when it
removes every blocking finding. TSV glossaries use `source`, `target`, `mode`,
`variants_json`, and `category`; `exact` protects text, while `inflectable` and
`preferred` provide guidance to context-capable engines. Cache identities are
fingerprinted; matching legacy caches are read-only imports marked for review.

__Plugin Homepage__: [https://translator.bookfere.com](https://translator.bookfere.com)

![Translation illustration](images/sample-en.png)

---

## Features

* Support both "Advanced Mode" and "Batch Mode" for different usage situations.
* Support languages supported by the selected translation engine (e.g. Google Translate supports 134 languages)
* Support multiple translation engines, including Google Translate, ChatGPT, Gemini, DeepL, etc.
* Support custom translation engines (you can configure to parse response in JSON or XML format)
* Support all ebook formats supported by Calibre (48 input formats, 20 output formats), as well as additional formats such as .srt
* Support to translate more than one ebooks. The translation process of each book is carried out simultaneously without affecting one another
* Support caching translated content, with no need to re-translate after request failure or network interruption
* Provide a large number of customization settings, such as saving translated ebooks to Calibre library or designated location

---

## Manual

* [Tutorial](https://github.com/bookfere/Ebook-Translator-Calibre-Plugin/wiki#a-brief-tour)
* [Installation](https://github.com/bookfere/Ebook-Translator-Calibre-Plugin/wiki/English#installation)
* [Usage](https://github.com/bookfere/Ebook-Translator-Calibre-Plugin/wiki/English#usage)
* [Settings](https://github.com/bookfere/Ebook-Translator-Calibre-Plugin/wiki/English#settings)

---

## Community maintenance

This fork follows the upstream
[bookfere/Ebook-Translator-Calibre-Plugin](https://github.com/bookfere/Ebook-Translator-Calibre-Plugin)
project. Report issues for this community build in the
[community issue tracker](https://github.com/yangguo/Ebook-Translator-Calibre-Plugin/issues)
and download updates from the
[community Releases page](https://github.com/yangguo/Ebook-Translator-Calibre-Plugin/releases).

---

## Links

* [GitHub ](https://github.com/bookfere/Ebook-Translator-Calibre-Plugin)
* [MobileRead](https://www.mobileread.com/forums/showthread.php?t=353052)
* [Release](https://github.com/bookfere/Ebook-Translator-Calibre-Plugin/releases)
* [Contributing](CONTRIBUTING.md)
* [Donate](https://www.paypal.com/paypalme/bookfere)

---

## License

[GNU General Public License v3.0](LICENSE)
