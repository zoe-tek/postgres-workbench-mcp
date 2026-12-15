from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import pytest

from postgres_mcp import server


@pytest.mark.parametrize(("tool", "arguments"), [(server.analyze_query_indexes, {"queries": ["SELECT 1"]}), (server.analyze_workload_indexes, {})])
@pytest.mark.asyncio
async def test_llm_advisor_opt_in(monkeypatch, tool, arguments):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    driver = AsyncMock()
    monkeypatch.setattr(server, "get_sql_driver", driver)
    llm = MagicMock()
    monkeypatch.setattr(server, "LLMOptimizerTool", llm)
    dta = MagicMock()
    monkeypatch.setattr(server, "DatabaseTuningAdvisor", dta)
    monkeypatch.setattr(server, "TextPresentation", MagicMock(return_value=AsyncMock()))

    with pytest.raises(server.ToolError, match="--enable-llm-advisor"):
        await tool(**arguments, method="llm")
    driver.assert_not_awaited()
    llm.assert_not_called()

    monkeypatch.setattr(server, "llm_advisor_enabled", True)
    await tool(**arguments)
    dta.assert_called_once()
    llm.assert_not_called()
    await tool(**arguments, method="llm")
    llm.assert_called_once()
