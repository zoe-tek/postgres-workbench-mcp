"""Test-only replay model for plain, nonunique B-trees. Never feeds advisor decisions."""

import math
from typing import Any

MIB = 1024**2

# Only public metadata; no exact cardinalities, table contents or physical index sizes.
METADATA = """
SELECT a.attname, a.atttypid, a.atttypmod, a.attoptions, co.collisdeterministic,
       a.attoptions IS NULL AS options_null, cardinality(a.attoptions) AS option_count,
       EXISTS (SELECT 1 FROM unnest(a.attoptions) AS opt(item)
               WHERE split_part(opt.item, '=', 1) IN ('n_distinct', 'n_distinct_inherited')) AS ndv_override,
       s.null_frac = 0 AS zero_nulls,
       c.reltuples, c.relpages, pg_relation_size(c.oid) AS heap_bytes,
       current_setting('block_size')::integer AS block_size,
       s.avg_width, s.n_distinct, s.null_frac
FROM pg_catalog.pg_class c
JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid
LEFT JOIN pg_catalog.pg_collation co ON co.oid = a.attcollation
LEFT JOIN pg_catalog.pg_stats s ON s.schemaname = n.nspname AND s.tablename = c.relname
    AND s.attname = a.attname AND NOT s.inherited
WHERE n.nspname = 'public' AND c.relname = 'shadow_probe' AND a.attnum > 0 AND NOT a.attisdropped
"""
JOINT = """SELECT n_distinct IS NOT NULL AS available FROM pg_catalog.pg_stats_ext
           WHERE schemaname = 'public' AND tablename = 'shadow_probe' AND NOT inherited"""


def shadow_bytes(baseline: int, columns: list[dict[str, Any]], *, deduplicate: bool) -> tuple[int, str]:
    """Guarded 2F.2 packing approximation; not a bound, even after these checks."""
    if baseline <= 0:
        raise ValueError("Missing baseline")
    if not deduplicate or len(columns) != 1:
        return baseline, "unsupported"
    col = columns[0]
    block = col["block_size"]
    rows = math.ceil(col["reltuples"])
    distinct = col["n_distinct"]
    if rows <= 0 or not distinct or not math.isfinite(distinct) or not col["avg_width"] or col["avg_width"] <= 0:
        return baseline, "missing"
    if block != 8192 or col["relpages"] <= 0 or col["relpages"] * block != col["heap_bytes"]:
        return baseline, "layout"
    # Use server-side predicates, not Python truthiness of a returned array
    # or equality between a possibly text-encoded fraction and an integer.
    if col.get("ndv_override") is not False:
        return baseline, "override" if col.get("ndv_override") is True else "unknown_options"
    if col.get("zero_nulls") is not True:
        return baseline, "nulls" if col.get("zero_nulls") is False else "unknown_nulls"
    # Only built-in default operator classes in these fixtures. VARCHAR typmod
    # is a character limit plus four; reserve four UTF-8 bytes per character.
    width = {23: 4, 20: 8, 1082: 4}.get(col["atttypid"])
    if col["atttypid"] == 1043 and col["collisdeterministic"] is True and col["atttypmod"] > 4:
        width = 4 * (col["atttypmod"] - 4) + 4
    if width is None or width < col["avg_width"] or width > 768:
        return baseline, "unsupported"
    # Experimental uncertainty factor, not a PostgreSQL constant.
    keys = math.ceil(2 * (distinct if distinct > 0 else -distinct * rows))
    if keys * 2 >= rows:
        return baseline, "cardinality"
    header = ((8 + width + 7) // 8) * 8
    # 8 KiB bulk builds: aligned posting tuple cap, 6 bytes per heap TID.
    capacity = (808 - header) // 6
    groups = keys + (rows - keys) // capacity
    payload = rows * 6 + groups * (header + 4 + 7)
    leaf = (block - 40) * 90 // 100 - 816 - (header + 12)
    fanout = (block - 40) * 70 // 100 // (header + 12)
    level = math.ceil(payload / leaf)
    pages = 1 + level
    while level > 1:
        level = math.ceil(level / fanout)
        pages += level
    return min(baseline, pages * block), "modeled"


def boundaries(physical: int) -> list[int]:
    ceiling = math.ceil(physical / MIB)
    return sorted({1, max(1, ceiling - 1), ceiling, ceiling + 1})


def budget_metrics(baseline: int, shadow: int, physical: int) -> dict[str, int]:
    """Modeled storage decisions only, not workload recommendations."""
    metrics = {"baseline": baseline, "shadow": shadow, "physical": physical}
    metrics["under_bytes"] = max(0, physical - shadow)
    for mib in boundaries(physical):
        limit = mib * MIB
        metrics[f"{mib}mib_recovered"] = int(max(physical, shadow) <= limit < baseline)
        metrics[f"{mib}mib_missed"] = int(physical <= limit < shadow)
        metrics[f"{mib}mib_overrun"] = int(shadow <= limit < physical)
        metrics[f"{mib}mib_new_overrun"] = int(shadow <= limit < min(physical, baseline))
    return metrics
