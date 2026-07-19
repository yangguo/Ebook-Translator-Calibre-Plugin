from abc import ABC, abstractmethod

from .base import Base


class GenAI(Base, ABC):
    """Each GenAI model should inherit this class to use specific methods."""

    literal_person_name_rule = (
        'Translate personal names using only the name components explicitly '
        'present in the source. Never infer, expand, or complete a missing '
        'given name or family name from context, prior knowledge, or the '
        'identity of a known person. If the source contains only a family '
        'name or only a given name, preserve that same scope in the '
        'translation. ')

    prompt: str
    models: list[str]
    model: str | None
    samplings: list
    sampling: str
    temperature: float
    top_p: float
    top_k: int

    @abstractmethod
    def get_models(self) -> list[str]:
        """Automatically get the models for the engine."""
