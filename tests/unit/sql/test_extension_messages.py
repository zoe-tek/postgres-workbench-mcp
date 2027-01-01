from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import pytest

from postgres_mcp.sql.extension_utils import check_hypopg_installation_status
from postgres_mcp.sql.safe_sql import SafeSqlDriver
from postgres_mcp.sql.sql_driver import SqlDriver


@pytest.mark.asyncio
@pytest.mark.parametrize("style", ["plain", "markdown"])
@pytest.mark.parametrize("state", ["installed", "available", "unavailable"])
async def test_hypopg_guidance(monkeypatch, style, state):
    installed = [SqlDriver.RowResult({"extversion": "1.4"})] if state == "installed" else []
    available = [SqlDriver.RowResult({"default_version": "1.4"})] if state == "available" else []
    lookup = AsyncMock(side_effect=[installed, available])
    monkeypatch.setattr(SafeSqlDriver, "execute_param_query", lookup)
    driver = MagicMock(spec=SqlDriver)
    ready, message = await check_hypopg_installation_status(driver, message_type=style)
    assert ready == (state == "installed")
    assert ("**hypopg**" in message) == (style == "markdown")
    assert lookup.await_count == (1 if ready else 2)
    driver.execute_query.assert_not_called()
    if ready:
        assert "already installed" in message
        return
    assert "database administrator" in message
    assert "EXPLAIN without hypothetical indexes" in message
    for unwanted in ("execute_query", "execute_sql", "CREATE EXTENSION", "DROP EXTENSION"):
        assert unwanted not in message
    if state == "available":
        assert "not currently installed" in message
    else:
        assert "not available on this PostgreSQL server" in message
