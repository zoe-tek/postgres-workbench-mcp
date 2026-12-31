import psycopg
import pytest

from postgres_mcp.database_health.sequence_health_calc import SequenceHealthCalc
from postgres_mcp.sql import SafeSqlDriver
from postgres_mcp.sql import SqlDriver


@pytest.mark.asyncio
async def test_sequence_health_with_partial_access(test_postgres_connection_string):
    uri, _ = test_postgres_connection_string
    async with await psycopg.AsyncConnection.connect(uri, autocommit=True) as conn:
        await conn.execute("CREATE ROLE sequence_reader NOLOGIN")
        await conn.execute("CREATE SEQUENCE public.denied_seq START 2100000000")
        await conn.execute('CREATE SEQUENCE public."visible.seq" START 2000000000')
        await conn.execute("""CREATE TABLE public.sequence_probe (
            private_id integer DEFAULT nextval('public.denied_seq'),
            id integer DEFAULT nextval('public."visible.seq"'))""")
        await conn.execute("GRANT USAGE ON SEQUENCE public.denied_seq TO sequence_reader")
        await conn.execute('GRANT SELECT ON SEQUENCE public."visible.seq" TO sequence_reader')
        await conn.execute("SET ROLE sequence_reader")
        driver = SqlDriver(conn)
        for reader in (driver, SafeSqlDriver(driver)):
            report = await SequenceHealthCalc(reader).sequence_danger_check()
            assert "Incomplete sequence check" in report
            assert "public.visible.seq" in report
            assert "denied_seq" not in report
            assert "2,100,000,000" not in report
