[English](README.md) · __简体中文__

---

# 电子书翻译器（Calibre 插件）

![Ebook Translator Calibre Plugin](images/logo.png)

一个可以将电子书翻译成指定语言（原文译文对照）的 Calibre 插件。

## 翻译质量（v2.6）

插件会检查空输出、占位符、分段、URL、数字、未变化输出、异常长度和重复内容。阻断问题会进入“需要复核”；警告在确认后仍可输出。结构修复可选，最多额外调用两次模型，且仅在消除全部阻断问题后采用。TSV 术语表使用 `source`、`target`、`mode`、`variants_json`、`category`；`exact` 保护原词，`inflectable` 和 `preferred` 为支持上下文的引擎提供提示。缓存身份使用指纹；匹配的旧缓存只读导入并标为待复核。

__插件主页__：[https://translator.bookfere.com](https://translator.bookfere.com)

![Translation illustration](images/sample-sc.png)

---

## 主要功能

* 支持所选翻译引擎所支持的语言（如 Google 翻译支持 134 种）
* 支持多种翻译引擎，包括 Google 翻译、ChatGPT、Gemini、DeepL 等
* 支持自定义翻译引擎（支持解析 JSON 和 XML 格式响应）
* 支持所有 Calibre 所支持的电子书格式（输入 48 种，输出 20 种）以及 .srt 等额外格式
* 支持批量翻译电子书，每本书的翻译过程同时进行互不影响
* 支持缓存翻译内容，在请求失败或网络中断后无需重新翻译
* 提供大量自定义设置，如将翻译的电子书存到 Calibre 书库或指定位置

---

## 用户手册

* [安装插件](https://github.com/bookfere/Ebook-Translator-Calibre-Plugin/wiki/简体中文#安装插件)
* [使用方法](https://github.com/bookfere/Ebook-Translator-Calibre-Plugin/wiki/简体中文#使用方法)
* [设置说明](https://github.com/bookfere/Ebook-Translator-Calibre-Plugin/wiki/简体中文#设置说明)

---

## 相关链接

* [GitHub](https://github.com/bookfere/Ebook-Translator-Calibre-Plugin)
* [MobileRead](https://www.mobileread.com/forums/showthread.php?t=353052)
* [发布页面](https://github.com/bookfere/Ebook-Translator-Calibre-Plugin/releases)
* [详细介绍](https://bookfere.com/post/1057.html)
* [贡献代码](CONTRIBUTING.md)
* [捐助页面](https://bookfere.com/donate)

---

## 许可证

[GNU General Public License v3.0](LICENSE)
