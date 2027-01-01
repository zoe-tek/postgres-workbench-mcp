"""Use only the disposable PostgreSQL fixture, never an external DATABASE_URI."""

import asyncio

import psycopg
import pytest

from postgres_mcp.sql.sql_driver import DbConnPool
from postgres_mcp.sql.sql_driver import SqlDriver


@pytest.mark.asyncio
async def test_database_timeout_then_reconnect(test_postgres_connection_string):
    uri, _version = test_postgres_connection_string
    pool = DbConnPool(uri + "?options=-c%20statement_timeout%3D500")
    driver = SqlDriver(conn=pool)
    try:
        async with asyncio.timeout(15):
            with pytest.raises(psycopg.errors.QueryCanceled, match="statement timeout"):
                await driver.execute_query("SELECT pg_sleep(5)")
            rows = await driver.execute_query("SELECT 317 AS recovered")
            assert rows and rows[0].cells == {"recovered": 317}
            assert pool.is_valid
    finally:
        await pool.close()


@pytest.mark.asyncio
async def test_cancel_in_flight_query_releases_transaction(test_postgres_connection_string):
    uri, _version = test_postgres_connection_string
    pool = DbConnPool(uri + "?application_name=cancel_probe")
    driver = SqlDriver(conn=pool)
    try:
        async with asyncio.timeout(20), await psycopg.AsyncConnection.connect(uri, autocommit=True) as monitor:
            async with asyncio.TaskGroup() as group:
                task = group.create_task(driver.execute_query("SELECT pg_sleep(30)", force_readonly=True))
                while True:
                    cursor = await monitor.execute(
                        "SELECT pid FROM pg_stat_activity WHERE application_name='cancel_probe' AND state='active' AND wait_event='PgSleep'"
                    )
                    active = await cursor.fetchone()
                    if active:
                        break
                    await asyncio.sleep(0.05)
                task.cancel()
            assert task.cancelled()
            rows = await driver.execute_query("SELECT 318 AS recovered", force_readonly=True)
            assert rows and rows[0].cells == {"recovered": 318}
            while True:
                cursor = await monitor.execute("SELECT 1 FROM pg_stat_activity WHERE pid=%s AND xact_start IS NOT NULL", (active[0],))
                if not await cursor.fetchone():
                    break
                await asyncio.sleep(0.05)
    finally:
        await pool.close()
