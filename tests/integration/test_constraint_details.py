from ast import literal_eval
from unittest.mock import patch

import psycopg
import pytest

from postgres_mcp import server
from postgres_mcp.sql import SafeSqlDriver
from postgres_mcp.sql import SqlDriver


@pytest.mark.asyncio
async def test_same_named_constraints_for_reader(test_postgres_connection_string):
    dsn, _ = test_postgres_connection_string
    # Use only the disposable container; closing this session also discards SET ROLE.
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as conn:
        await conn.execute("CREATE ROLE wb_reader NOLOGIN")
        await conn.execute("CREATE TABLE parent (a int, b int, PRIMARY KEY (a, b))")
        await conn.execute("CREATE TABLE first_child (x int, y int, CONSTRAINT shared_fk FOREIGN KEY (y, x) REFERENCES parent)")
        await conn.execute("CREATE TABLE other_child (u int, v int, CONSTRAINT shared_fk FOREIGN KEY (u, v) REFERENCES parent)")
        await conn.execute("GRANT SELECT ON first_child, other_child TO wb_reader")
        raw = SqlDriver(conn=conn)
        for role in ("owner", "reader"):
            if role == "reader":
                await conn.execute("SET ROLE wb_reader")
            for driver in (raw, SafeSqlDriver(raw, timeout=30)):
                with patch.object(server, "get_sql_driver", return_value=driver):
                    for table, columns in (("first_child", ["y", "x"]), ("other_child", ["u", "v"])):
                        response = await server.get_object_details("public", table, "table")
                        details = literal_eval(response[0].text)
                        assert details["constraints"] == [{"name": "shared_fk", "type": "FOREIGN KEY", "columns": columns}]
