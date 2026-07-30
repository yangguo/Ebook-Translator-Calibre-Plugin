class UnexpectedResult(Exception):
    pass


class ConversionFailed(Exception):
    pass


class ConversionAbort(Exception):
    pass


class TranslationFailed(Exception):
    pass


class TranslationRejected(TranslationFailed):
    """The provider explicitly declined this translation request."""
    pass


class TranslationContentFiltered(TranslationRejected):
    """The provider content filter blocked this translation."""
    pass


class TranslationCanceled(Exception):
    pass


class BadApiKeyFormat(TranslationCanceled):
    pass


class NoAvailableApiKey(TranslationCanceled):
    pass


class UnsupportedModel(Exception):
    pass


class UnsupportedPromptContext(Exception):
    pass
