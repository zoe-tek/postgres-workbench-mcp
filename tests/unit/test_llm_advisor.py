from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import pytest
from pglast import parse_sql
from pglast.ast import SelectStmt

from postgres_mcp import server
from postgres_mcp.index import llm_opt
from postgres_mcp.index.llm_opt import Index
from postgres_mcp.index.llm_opt import LLMOptimizerTool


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


@pytest.mark.asyncio
async def test_model_request_without_external_calls(monkeypatch):
    advisor = LLMOptimizerTool(AsyncMock())
    client = MagicMock()
    create = client.chat.completions.create
    create.return_value.alternatives = []
    monkeypatch.setattr(llm_opt, "OpenAI", MagicMock())
    monkeypatch.setattr(llm_opt.instructor, "from_openai", MagicMock(return_value=client))
    monkeypatch.setattr(llm_opt.ExplainPlanTool, "explain", AsyncMock(return_value=MagicMock(value={})))
    monkeypatch.setattr(advisor, "_get_table_size", AsyncMock(return_value=1024))
    monkeypatch.setattr(advisor, "_evaluate_configuration_cost", AsyncMock(return_value=10.0))
    monkeypatch.setattr(advisor, "_extract_indexes_from_explain_plan_with_columns", AsyncMock(return_value=set()))
    query = "SELECT id FROM orders"
    stmt = parse_sql(query)[0].stmt
    assert isinstance(stmt, SelectStmt)
    await advisor._generate_recommendations([(query, stmt, 1.0)])  # pyright: ignore[reportPrivateUsage]
    create.assert_called_once()
    assert create.call_args.kwargs["model"] == "gpt-5.4-mini"
    assert "temperature" not in create.call_args.kwargs


class FormattingAdvisor(LLMOptimizerTool):
    """Exercise the shared final formatter without model or planner calls."""

    async def format_indexes(self, indexes: set[Index], size: int | None = None):
        if size is not None:
            for index in indexes:
                self._size_estimate_cache[index.to_index_definition()] = size
        candidates = {index.to_index_recommendation() for index in indexes}
        return await self._format_recommendations([], (candidates, 10.0))


@pytest.mark.asyncio
@pytest.mark.parametrize(("size", "count"), [(524288, 2), (524289, 1), (1048577, 0)])
async def test_llm_formatting_enforces_cumulative_budget(monkeypatch, size, count):
    advisor = FormattingAdvisor(AsyncMock())
    advisor.budget_mb = 1
    monkeypatch.setattr(advisor, "_evaluate_configuration_cost", AsyncMock(return_value=10.0))
    indexes = {Index(table_name="orders", columns=(column,)) for column in ("id", "customer")}
    results = await advisor.format_indexes(indexes, size)
    assert len(results) == count
    for result in results:
        assert result.index_recommendation in {index.to_index_recommendation() for index in indexes}
        assert result.index_recommendation.estimated_size_bytes == size


@pytest.mark.asyncio
async def test_llm_formatting_rejects_missing_statistics(monkeypatch):
    driver = AsyncMock()
    driver.execute_query.return_value = []
    advisor = FormattingAdvisor(driver)
    advisor.budget_mb = 1
    monkeypatch.setattr(advisor, "_evaluate_configuration_cost", AsyncMock(return_value=10.0))
    candidate = Index(table_name="orders", columns=("id",))
    with pytest.raises(ValueError, match="missing column statistics"):
        await advisor.format_indexes({candidate})
