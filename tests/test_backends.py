import pytest

from core import VisionConfig
from core.session import get_backend

BACKENDS = ["gemini", "openai"]


@pytest.mark.parametrize("backend", BACKENDS)
def test_one_config_builds_every_backend(backend):
    # The point of the abstraction: nothing above this line is backend-specific.
    config = VisionConfig(api_key="test-key", system_instruction="Be brief.")

    llm = get_backend(backend)(config)

    assert llm is not None


@pytest.mark.parametrize("backend", BACKENDS)
def test_language_is_optional(backend):
    config = VisionConfig(api_key="test-key", language=None)

    assert get_backend(backend)(config) is not None


@pytest.mark.parametrize("backend", BACKENDS)
def test_language_accepts_a_plain_code(backend):
    config = VisionConfig(api_key="test-key", language="en")

    assert get_backend(backend)(config) is not None


@pytest.mark.parametrize("backend", BACKENDS)
def test_impatient_turn_detection_still_builds(backend):
    config = VisionConfig(api_key="test-key", patient_turn_detection=False)

    assert get_backend(backend)(config) is not None


def test_gemini_accepts_a_pipecat_language_enum():
    from pipecat.transcriptions.language import Language

    config = VisionConfig(api_key="test-key", language=Language.DE)

    assert get_backend("gemini")(config) is not None


def test_a_custom_backend_can_be_passed_directly():
    sentinel = object()
    config = VisionConfig(api_key="test-key")

    assert get_backend(lambda c: sentinel)(config) is sentinel


def test_unknown_backend_is_rejected():
    with pytest.raises(ValueError, match="unknown backend"):
        get_backend("llama")


def test_language_code_normalizes_an_enum():
    from pipecat.transcriptions.language import Language

    assert VisionConfig(api_key="k", language=Language.DE).language_code() == "de"
    assert VisionConfig(api_key="k", language="en").language_code() == "en"
    assert VisionConfig(api_key="k").language_code() is None
