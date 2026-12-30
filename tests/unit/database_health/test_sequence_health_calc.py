"""Unit tests for SequenceHealthCalc, specifically _parse_sequence_name parsing."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from postgres_mcp.database_health.sequence_health_calc import SequenceHealthCalc


class TestParseSequenceName:
    """Tests for _parse_sequence_name method."""

    @pytest.fixture
    def calc(self):
        """Create a SequenceHealthCalc instance with a mock driver."""
        # We only need the instance for calling _parse_sequence_name
        # which doesn't use the sql_driver
        return SequenceHealthCalc(sql_driver=None)  # type: ignore[arg-type]

    def test_simple_sequence(self, calc):
        """Parse simple unquoted sequence name."""
        schema, name = calc._parse_sequence_name("nextval('my_seq'::regclass)")
        assert schema == "public"
        assert name == "my_seq"

    def test_sequence_with_schema(self, calc):
        """Parse sequence with explicit schema."""
        schema, name = calc._parse_sequence_name("nextval('myschema.my_seq'::regclass)")
        assert schema == "myschema"
        assert name == "my_seq"

    def test_uppercase_sequence(self, calc):
        """Parse uppercase sequence name (quoted in PostgreSQL)."""
        schema, name = calc._parse_sequence_name("nextval('\"UpperCaseSeq\"'::regclass)")
        assert schema == "public"
        assert name == "UpperCaseSeq"

    def test_uppercase_with_schema(self, calc):
        """Parse uppercase sequence with schema."""
        schema, name = calc._parse_sequence_name('nextval(\'"MySchema"."MySeq"\'::regclass)')
        assert schema == "MySchema"
        assert name == "MySeq"

    def test_text_cast_format(self, calc):
        """Parse sequence with text cast format."""
        schema, name = calc._parse_sequence_name("nextval(('my_seq'::text)::regclass)")
        assert schema == "public"
        assert name == "my_seq"

    def test_serial_sequence_naming(self, calc):
        """Parse auto-generated SERIAL sequence name."""
        schema, name = calc._parse_sequence_name("nextval('users_id_seq'::regclass)")
        assert schema == "public"
        assert name == "users_id_seq"

    def test_uppercase_table_serial(self, calc):
        """Parse sequence from uppercase table with SERIAL column."""
        # PostgreSQL generates: "TableName_column_seq"
        schema, name = calc._parse_sequence_name("nextval('\"UpperCaseOrders_id_seq\"'::regclass)")
        assert schema == "public"
        assert name == "UpperCaseOrders_id_seq"

    def test_sequence_name_with_dot(self, calc):
        """A quoted dot is part of the name, not a schema separator."""
        schema, name = calc._parse_sequence_name("nextval('\"my.seq\"'::regclass)")
        assert schema == "public"
        assert name == "my.seq"

    @pytest.mark.parametrize(
        ("reference", "expected"),
        [
            ('"sales.eu"."order.id"', ("sales.eu", "order.id")),
            ('public."an""id.seq"', ("public", 'an"id.seq')),
            ("\"O''Brien.seq\"", ("public", "O'Brien.seq")),
            ('"sales.eu".order_id', ("sales.eu", "order_id")),
            ('"unterminated', ("public", "")),
            ("a.b.c", ("public", "")),
            ("a..b", ("public", "")),
        ],
    )
    def test_qualified_identifiers(self, calc, reference, expected):
        assert calc._parse_sequence_name(f"nextval(('{reference}'::text)::regclass)") == expected


@pytest.mark.asyncio
async def test_sequence_privilege_uses_literal_and_from_uses_identifier():
    driver = AsyncMock()
    column = dict(table="orders", column="id", column_type="integer", default_value="nextval('\"O''Brien.seq\"'::regclass)")
    driver.execute_query.side_effect = [[SimpleNamespace(cells=column)], [SimpleNamespace(cells={"last_value": 2_000_000_000, "readable": True})]]
    warning = await SequenceHealthCalc(driver).sequence_danger_check()
    assert "public.O'Brien.seq" in warning
    sql = driver.execute_query.await_args.args[0]
    assert "has_sequence_privilege('\"public\".\"O''Brien.seq\"', 'SELECT')" in sql
    assert 'FROM "public"."O\'Brien.seq"' in sql
