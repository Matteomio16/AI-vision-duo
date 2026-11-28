import pytest

from core import VisionConfig
from core.session import get_backend


def test_gemini_backend_builds_with_tools_and_resolution():
    from pipecat.adapters.schemas.function_schema import FunctionSchema
    from pipecat.adapters.schemas.tools_schema import ToolsSchema

    fn = FunctionSchema(
        name="ping",
        description="test tool",
        properties={},
        required=[],
    )

    async def handler(params):
        await params.result_callback({"ok": True})

    config = VisionConfig(
        api_key="test-key",
        system_instruction="Be brief.",
        media_resolution="HIGH",
        tools=ToolsSchema(standard_tools=[fn]),
        tool_handlers={"ping": handler},
    )
    llm = get_backend("gemini")(config)
    assert llm is not None


def test_gemini_accepts_plain_and_enum_language():
    from pipecat.transcriptions.language import Language

    assert get_backend("gemini")(VisionConfig(api_key="k", language=None)) is not None
    assert get_backend("gemini")(VisionConfig(api_key="k", language="de")) is not None
    assert get_backend("gemini")(VisionConfig(api_key="k", language=Language.EN)) is not None


def test_unknown_backend_is_rejected():
    with pytest.raises(ValueError, match="unknown backend"):
        get_backend("llama")
