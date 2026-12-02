import pytest
from text_test_support import ENCODING
from visual_test_support import template_rules

from spotultra.core import dax, settings
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.discovery import joins, profile, render, typehints


def _table(name, rows, *columns):
    return {"name": name, "table": f"raw {name}", "rows": rows, "columns": [{"name": c, "distinct": d, "blank": b} for c, d, b in columns]}


def test_join_candidates_need_name_affinity():
    users = _table("AppUser", 10, ("AppUserID", 10, 0))
    orders = _table("Order", 100, ("OrderID", 100, 0), ("OwnerUserID", 8, 0), ("RegardingObjectID", 50, 0), ("ParentOrderID", 5, 90))
    pairs = {(c["name"], kt["name"]) for _, c, kt, _, _ in joins.candidates([users, orders])}
    assert ("OwnerUserID", "AppUser") in pairs
    assert ("ParentOrderID", "Order") in pairs
    assert ("OwnerUserID", "Order") not in pairs
    assert not any(c == "RegardingObjectID" for c, _ in pairs)


@pytest.mark.parametrize("database", [False, True])
def test_join_can_be_confirmed_with_one_distinct_child_key(database):
    customers = _table("Customers", 2, ("CustomerID", 2, 0))
    orders = _table("Orders", 10000, ("CustomerID", 1, 0))
    pairs = joins.candidates([customers, orders], database=database)
    link = {"from": "Orders[CustomerID]", "to": "Customers[CustomerID]"}
    assert joins.links(pairs) == [link]
    assert joins.confirmed(pairs, [{"i": 0, "orphans": 0}]) == [link]
    assert joins.confirmed(pairs, [{"i": 0, "orphans": 1}]) == []
    empty_keys = _table("Orders", 10000, ("CustomerID", 0, 10000))
    assert joins.candidates([customers, empty_keys], database=database) == []


@pytest.mark.parametrize("database", [False, True])
def test_sku_relationship_uses_matching_names_and_verified_keys(database):
    products = _table("Products", 3, ("SKU", 3, 0))
    orders = _table("Orders", 4, ("sku", 2, 0))
    link = {"from": "Orders[sku]", "to": "Products[SKU]"}
    pairs = joins.candidates([orders, products], database=database)
    assert joins.links(pairs) == [link]
    assert joins.confirmed(pairs, [{"i": 0, "orphans": 0}]) == [link]
    assert joins.confirmed(pairs, [{"i": 0, "orphans": 1}]) == []
    assert joins.confirmed(pairs, [{"i": 0}]) == []
    products["columns"][0]["distinct"] = 2
    assert joins.candidates([orders, products], database=database) == []
    products["columns"][0].update(distinct=3, blank=1)
    assert joins.candidates([orders, products], database=database) == []


def test_foreign_key_words_can_match_a_plural_parent_table():
    parent = _table("Customers", 3, ("ID", 3, 0))
    child = _table("Orders", 10, ("CustomerID", 2, 0))
    assert joins.links(joins.candidates([parent, child])) == [{"from": "Orders[CustomerID]", "to": "Customers[ID]"}]


def test_a_sampled_table_is_not_the_unique_side_of_a_join_candidate():
    orders = _table("Order", 100, ("OrderID", 100, 0), ("OwnerUserID", 8, 0))
    whole = _table("AppUser", 10, ("AppUserID", 10, 0))
    assert any(kt["name"] == "AppUser" for _, _, kt, _, _ in joins.candidates([whole, orders]))
    assert not any(kt["name"] == "AppUser" for _, _, kt, _, _ in joins.candidates([{**whole, "sampled": 10}, orders]))


def test_discover_needs_its_row_limit_from_the_source_or_the_catalog(catalog_root):
    from spotultra.core.catalog import layout as catalog_layout
    from spotultra.errors import SpecError

    assert settings.discovery(catalog_roots.catalog_root())["sample_rows"] == 1000
    (catalog_root / catalog_layout.SETTINGS_DIR / catalog_layout.DISCOVERY_FILE).unlink()
    with pytest.raises(SpecError, match="sample_rows"):
        settings.discovery(catalog_roots.catalog_root())


def test_a_table_that_returns_the_limit_is_marked_a_sample():
    schema = [{"Item": 0, "Name": "Id", "Position": 0, "TypeName": "Int64.Type"}]
    [whole] = profile.summarize({0: {"Name": "T"}}, schema, [{"Item": 0, "Rows": 9}], [], {}, limit=10)
    [cut] = profile.summarize({0: {"Name": "T"}}, schema, [{"Item": 0, "Rows": 10}], [], {}, limit=10)
    assert "sampled" not in whole and cut["sampled"] == 10
    plain, marked = (render.markdown("P", {"tables": [t], "joins": []}, 100) for t in (whole, cut))
    assert "## T (9 rows)" in plain and "are samples" not in plain
    assert "## T (10 rows profiled)" in marked and "are samples" in marked


def test_confirmed_keeps_best_contained_match():
    accounts = _table("Account", 3, ("AccountID", 3, 0), ("AccountName", 3, 0))
    orders = _table("Order", 9, ("OrderID", 9, 0), ("AccountKey", 3, 0))
    pairs = joins.candidates([accounts, orders])
    results = [{"i": i, "orphans": 0 if kc["name"] == "AccountID" else 3} for i, (_, _, _, kc, _) in enumerate(pairs)]
    assert {"from": "Order[AccountKey]", "to": "Account[AccountID]"} in joins.confirmed(pairs, results)
    assert all(j["to"] != "Account[AccountName]" for j in joins.confirmed(pairs, results))


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (["2024-01-23", "2026-11-29", "2025-02-28"], "date yyyy-MM-dd (100%)"),
        (["2024-01-01 08:58:44", "2025-12-31 17:03:23"], "datetime yyyy-MM-dd HH:mm:ss (100%)"),
        (["2024-01-01T08:58:44Z", "2025-12-31T17:03:23+01:00"], "datetimezone yyyy-MM-dd'T'HH:mm:sszzz (100%)"),
        (["31/01/2024", "05/02/2024", "12/12/2024"], "date dd/MM/yyyy (100%)"),
        (["01/31/2024", "02/05/2024"], "date MM/dd/yyyy (100%)"),
        (["3/15/75", "2/29/00", "15/03/75 12:30"], ""),
        (["2/29/2000"], "date MM/dd/yyyy (100%)"),
        (["2/29/1900", "02/29/0000"], ""),
        (["01/02/2024", "03/04/2024", "12/11/2023"], "date dd/MM/yyyy or MM/dd/yyyy: ambiguous (100%)"),
        (["12", "-4", "300"], "integer (100%)"),
        (["20240131", "20231201"], "integer (100%); or date yyyyMMdd"),
        (["1,234.50", "0.5", "12"], "decimal (67%)"),
        (["12,5", "3,25"], "decimal comma decimal (100%)"),
        (["Y", "N", "y"], "boolean (100%)"),
        (["true", "False"], "boolean (100%)"),
        (["2024-01-01", "2024-02-01", "2024-03-01", "n/a", "unknown"], "date yyyy-MM-dd (60%)"),
        (["Acme", "Zenith", "2024-01-01"], ""),
        (["00501", "02134", "10001"], "text code with leading zeros, keep as text (100%)"),
        (["007", "042", "123"], "text code with leading zeros, keep as text (100%)"),
        ([None, "", "  "], ""),
    ],
)
def test_parses_as(values, expected):
    assert typehints.infer(values) == expected


def test_summary_hints_text_and_any_columns_only_and_splits_null_and_empty():
    listed = {0: {"Name": "T", "Kind": "Sheet"}}
    schema = [
        {"Item": 0, "Name": "When", "Position": 0, "TypeName": "Text.Type"},
        {"Item": 0, "Name": "Id", "Position": 1, "TypeName": "Int64.Type"},
        {"Item": 0, "Name": "Mixed", "Position": 2, "TypeName": "Any.Type"},
    ]
    stats = [
        {"Item": 0, "Column": "When", "nonblank": 8, "distinct": 8, "min": "2024-01-01", "max": "2024-12-31"},
        {"Item": 0, "Column": "Id", "nonblank": 10, "distinct": 10, "min": "1", "max": "9", "nmin": 1, "nmax": 10},
        {"Item": 0, "Column": "Mixed", "nonblank": 10, "distinct": 10, "min": "1/1/2024 12:00:00 AM", "max": "x"},
    ]
    presence = [
        {"Item": 0, "Column": "When", "Kind": "text", "present": 9, "empty": 1},
        {"Item": 0, "Column": "Id", "Kind": "number", "present": 10, "empty": 0},
        {"Item": 0, "Column": "Mixed", "Kind": "date", "present": 8, "empty": 0},
        {"Item": 0, "Column": "Mixed", "Kind": "text", "present": 2, "empty": 0},
    ]
    samples = [{"Item": 0, "Column": "When", "sample": dax.SEPARATOR.join(["2024-03-01", "2024-05-09"])}]
    [t] = profile.summarize(listed, schema, [{"Item": 0, "Rows": 10}], stats, {}, presence, samples)
    when, ident, mixed = t["columns"]
    assert (when["null"], when["empty"], when["parses_as"]) == (1, 1, "date yyyy-MM-dd (100%)")
    assert ident["parses_as"] == "" and ident["null"] == 0
    assert mixed["kinds"] == "date 80%, text 20%"
    assert t["source"] == {"Name": "T", "Kind": "Sheet"}
    text = render.markdown("P", {"tables": [t], "joins": []}, 100)
    assert "type = native source type" in text
    assert "| When | Text | 1 | 1 | 8 | 2024-01-01 | 2024-12-31 | None-None | date yyyy-MM-dd (100%) |" in text
    assert "date 80%, text 20%" in text


def test_queries_read_the_kind_column():
    assert "[Kind]" in profile.presence_query() and "LEN('_Values'[Value]) = 0" in profile.presence_query()
    assert '[Kind] = "text"' in profile.sample_query(100) and "SAMPLE(" in profile.sample_query(100)


def _encode(values):
    return dax.SEPARATOR.join(v.replace("\\", "\\\\").replace("\t", "\\t") for v in values)


def test_samples_with_separator_or_pipe_inside_values_give_no_false_hint():
    listed = {0: {"Name": "T"}}
    schema = [{"Item": 0, "Name": c, "Position": i, "TypeName": "Text.Type"} for i, c in enumerate(["Pairs", "Ranges", "Long"])]
    stats = [{"Item": 0, "Column": c, "nonblank": 3, "distinct": 3} for c in ("Pairs", "Ranges", "Long")]
    samples = [
        {"Item": 0, "Column": "Pairs", "sample": _encode(["10\t20", "30\t40", "50\t60"])},
        {"Item": 0, "Column": "Ranges", "sample": _encode(["2024-01-01|2024-01-31", "2024-02-01|2024-02-29"])},
        {"Item": 0, "Column": "Long", "sample": _encode(["1", "2", "x" * 65, "y" * 65])},
    ]
    [t] = profile.summarize(listed, schema, [{"Item": 0, "Rows": 3}], stats, {}, None, samples)
    pairs, ranges, long = t["columns"]
    assert pairs["parses_as"] == "" and ranges["parses_as"] == ""
    assert long["parses_as"] == "integer (50%)"


def test_long_text_extrema_and_samples_reach_the_profile():
    for query in (profile.stats_query(100), profile.sample_query(100)):
        assert dax.string(dax.LONG) not in query
    low, high = "A" * 70, "Z" * 300
    values = ["1" * 70, "2" * 80, "3" * 90]
    schema = [{"Item": 0, "Name": "Code", "Position": 0, "TypeName": "Text.Type"}]
    stats = [{"Item": 0, "Column": "Code", "min": _encode([low]), "max": _encode([high])}]
    samples = [{"Item": 0, "Column": "Code", "sample": _encode(values)}]
    [table] = profile.summarize({0: {"Name": "T"}}, schema, [{"Item": 0, "Rows": 5}], stats, {}, samples=samples)
    [code] = table["columns"]
    assert (code["min"], code["max"]) == (low, high)
    assert code["parses_as"] == "integer (60%)"


def test_values_listing_decodes_to_exact_value_count_pairs():
    listing = profile.stats_query(250).partition('"values", IF(')[2]
    assert listing.startswith("DISTINCTCOUNT('_Values'[Value]) <= 250,") and "LEN(" not in listing
    long_label = "Hot Lead, Inbound" * 10
    listed = {0: {"Name": "T"}}
    schema = [{"Item": 0, "Name": "Code", "Position": 0, "TypeName": "Text.Type"}]
    text = dax.SEPARATOR.join([long_label, "2", _encode(["A (1)"]), "3", _encode(["tab\there"]), "1"])
    stats = [{"Item": 0, "Column": "Code", "nonblank": 6, "distinct": 3, "min": _encode(["A\\b"]), "max": dax.LONG, "values": text}]
    [t] = profile.summarize(listed, schema, [{"Item": 0, "Rows": 6}], stats, {})
    [code] = t["columns"]
    assert code["values"] == [{"value": long_label, "count": 2}, {"value": "A (1)", "count": 3}, {"value": "tab\there", "count": 1}]
    assert (code["min"], code["max"]) == ("A\\b", None)


@pytest.mark.parametrize("value", ["A|B", " lead", "trail ", "x\ny", "a\r\nb", "tab\there", 'say "hi"', "back\\slash", "a b", "plain"])
def test_render_keeps_one_row_per_column_and_quoting_is_reversible(value):
    import json

    column = {"name": value, "type": "Text", "null": 0, "empty": 0, "distinct": 1, "min": value, "max": value, "values": [{"value": value, "count": 1}]}
    text = render.markdown("P", {"tables": [{"name": value, "rows": 1, "columns": [column]}]}, 100)
    rows = [line for line in text.split("\n") if line.startswith("| ") and "Text" in line]
    assert len(rows) == 1 and rows[0].count("|") == 11, rows
    shown = render.cell(value)
    assert shown == value if value == "plain" else json.loads(shown) == value
    assert "|" not in shown and "\n" not in shown


def test_listed_values_with_commas_are_quoted():
    assert render._values([{"value": "Hot Lead, Inbound", "count": 2}, {"value": "A (1)", "count": 3}, {"value": "B", "count": 1}]) == (
        '"Hot Lead, Inbound" (2), "A (1)" (3), B (1)'
    )


def test_time_of_day_and_equal_columns_render_per_table():
    schema = [
        {"Item": 0, "Name": "At", "Position": 0, "TypeName": "DateTime.Type"},
        {"Item": 0, "Name": "On", "Position": 1, "TypeName": "DateTime.Type"},
        {"Item": 0, "Name": "Day", "Position": 2, "TypeName": "DateTime.Type"},
    ]
    times = [
        {"Item": 0, "Column": "At", "Hour": 8, "Rows": 6},
        {"Item": 0, "Column": "At", "Hour": 17, "Rows": 4},
        {"Item": 0, "Column": "Day", "Hour": 0, "Rows": 10},
    ]
    pairs = [{"Item": 0, "Column": "At", "Other": "On", "Equal": 10, "Rows": 10}, {"Item": 0, "Column": "At", "Other": "Day", "Equal": 0, "Rows": 10}]
    [t] = profile.summarize({0: {"Name": "T"}}, schema, [{"Item": 0, "Rows": 10}], [], {}, None, None, times, pairs)
    assert t["times"] == [{"column": "At", "hours": {"8": 6, "17": 4}}, {"column": "Day", "hours": {"0": 10}}]
    assert t["equal"][0] == {"column": "At", "other": "On", "equal": 10, "rows": 10}
    text = render.markdown("P", {"tables": [t], "joins": []}, 100)
    assert "Time of day: At hours 08-17, 2 distinct (10 rows); Day 00:00 on every row (date only, 10 rows)" in text
    assert "Equal columns: At = On on 10 of 10 rows" in text and "At = Day" not in text


def test_discovery_model_profiles_datetime_hours_and_pairs():
    from spotultra.core.discovery import models

    model = models.profiling("P Discovery", {"expressions": {}, "list_m": "L", "table_m": "T"}, 350, [{"Name": "T"}], ["T"])
    assert "Table.FirstN(t, 350)" in model.expressions["SampledTable"]
    assert "Table = SampledTable(SourceItem0)" in model.expressions["SourceItems"]
    assert "List.First(List.RemoveNulls(Table.Column(T, col)), null)" in model.expressions["IsDateTime"]
    times, pairs = model.expressions["ItemTimes"], model.expressions["ItemPairs"]
    assert "Time.Hour(DateTime.Time(d))" in times and "IsDateTime(T, _)" in times and "ToDateTime(Record.Field(_, col))" in times
    assert "try ToDateTime(Record.Field(_, a)) = ToDateTime(Record.Field(_, b)) otherwise false" in pairs
    assert "v is text and not (try DateTime.FromText(v))[HasError]" in model.expressions["IsDateTime"]
    assert "Found = try ForcedTable(ItemTimes(r))" in model.table("_Times").m and "Found = try ForcedTable(ItemPairs(r))" in model.table("_Pairs").m


def test_each_item_contributes_under_try_and_a_failure_is_a_row_in_its_own_table():
    from spotultra.core.discovery import models

    listed = [{"Name": "Orders"}, {"Name": "orders"}]
    model = models.profiling("P Discovery", {"expressions": {"Source": "S"}, "list_m": "L", "table_m": "T"}, None, listed, ["A", "B"])
    assert (model.expressions["SourceItem0"], model.expressions["SourceItem1"]) == ("A", "B")
    assert '[Item = 0, Name = "Orders", Table = SampledTable(SourceItem0)]' in model.expressions["SourceItems"]
    assert '[Item = 1, Name = "orders", Table = SampledTable(SourceItem1)]' in model.expressions["SourceItems"]
    assert "Table.Buffer(t)" in model.expressions["ForcedTable"] and "(v) => v = v" in model.expressions["ForcedTable"]
    values = model.expressions["ItemValues"]
    written = '[Format = "yyyy-MM-dd HH:mm:ss", Culture = "en-US"])'
    assert f"if _ is datetimezone then DateTime.ToText(DateTimeZone.RemoveZone(DateTimeZone.ToUtc(_)), {written}" in values
    assert f"if _ is datetime then DateTime.ToText(_, {written}" in values
    assert "if _ is date or _ is time then ValueText(_)" in values and 'else Text.From(_, "en-US")}})),' in values
    for table, function, kind in (("_Schema", "ItemSchema", "schema"), ("_Rows", "ItemRows", "rows"), ("_Values", "ItemValues", "values")):
        found = model.table(table)
        assert f"Found = try ForcedTable({function}(r))" in found.m and "if Found[HasError] then" in found.m
        assert f'[Item = r[Item], Failed = "{kind}", Message = Found[Error][Message]]' in found.m and "MissingField.UseNull" in found.m
        assert [(c.name, c.type) for c in found.columns][-2:] == [("Failed", "string"), ("Message", "string")]
        assert (found.columns[0].name, found.columns[0].type) == ("Item", "int64")
    assert "_Errors" not in [t.name for t in model.tables]
    assert "Table.FirstN(t, 7)" in models.profiling("P", {"expressions": {}, "list_m": "L", "table_m": "T"}, 7, listed, ["A", "B"]).expressions["SampledTable"]
    for query in (profile.stats_query(250), profile.presence_query(), profile.sample_query(100)):
        assert "FILTER(ALL('_Values'[Failed]), ISBLANK('_Values'[Failed]))" in query
    assert profile.failures_query("_Values") == "EVALUATE FILTER('_Values', NOT ISBLANK('_Values'[Failed]))"


def test_the_listing_model_holds_only_the_source_its_list_and_each_value_kind():
    from spotultra.core.discovery import models

    source = {
        "expressions": {"Source": "S", "Root": "R"},
        "list_m": " L ",
        "table_m": 'Web.Contents("{{Name}}")',
        "freshness_m": "F",
        "list_columns": ["Name", "Index"],
    }
    model = models.listing("P Discovery", source)
    assert [t.name for t in model.tables] == ["_Tables", "_Freshness"]
    assert set(model.expressions) == {"Source", "Root", "SourceTables", "ValueKind", "ValueText"} and model.expressions["SourceTables"] == "L"
    listed = model.table("_Tables")
    assert [c.name for c in listed.columns] == ["Name", "Index", "Name Kind", "Index Kind"]
    assert 'Table.AddColumn(SourceTables, "Name Kind", each ValueKind(Record.Field(_, "Name")), type text)' in listed.m
    assert '{"Index", ValueText, type nullable text}' in listed.m
    assert 'Date.ToText(v, [Format = "yyyy-MM-dd", Culture = "en-US"])' in model.expressions["ValueText"]
    assert [t.name for t in models.listing("P", {**source, "freshness_m": None}).tables] == ["_Tables"]


def test_recency_sets_file_write_date_against_latest_data_date():
    schema = [
        {"Item": 0, "Name": "ActualDate", "Position": 0, "TypeName": "DateTime.Type"},
        {"Item": 1, "Name": "Code", "Position": 0, "TypeName": "Text.Type"},
    ]
    listed = {0: {"Name": "Activity"}, 1: {"Name": "Ref"}}
    freshness = {"Activity": "2026-07-10T15:28:06", "Ref": "2026-07-10T15:28:09"}
    times = [{"Item": 0, "Column": "ActualDate", "Hour": 9, "Rows": 5}]
    latest = [{"Item": 0, "Column": "ActualDate", "latest": "2026-01-15T00:00:00"}]
    profiles = profile.summarize(listed, schema, [{"Item": 0, "Rows": 5}, {"Item": 1, "Rows": 2}], [], freshness, None, None, times, [], latest)
    assert profiles[0]["latest_date"] == "2026-01-15" and profiles[0]["latest_column"] == "ActualDate" and "latest_date" not in profiles[1]
    recency = profile.recency(profiles)
    assert recency == {
        "tables": [{"table": "Activity", "written": "2026-07-10", "latest": "2026-01-15", "column": "ActualDate", "gap_days": 176}],
    }
    text = render.markdown("P", {"tables": profiles, "joins": [], "recency": recency}, 100)
    assert "| Activity | 2026-07-10 | 2026-01-15 | ActualDate | 176 |" in text
    assert "requirement decision" not in text
    assert profile.recency([{"name": "T"}]) is None


def test_recency_query_limits_itself_to_datetime_columns():
    query = profile.recency_query()
    assert "TREATAS(CALCULATETABLE(SUMMARIZE('_Times'" in query and "DATEVALUE('_Values'[Value])" in query
    assert query.count("ISBLANK(") == 2


def test_the_draft_types_every_whole_number_width_and_currency_and_number():
    from spotultra.core.discovery import draft

    native = draft._native()
    assert [native[name] for name in ("Int32", "Int16", "Int8", "Currency", "Number")] == ["int64", "int64", "int64", "decimal", "double"]
    assert native["Int64"] == "int64" and "Percentage" not in native


def test_model_draft_types_columns_hides_keys_and_relates_dates(tmp_path, project_dir):

    from spotultra.commands.shared.publish.navigation import model_source
    from spotultra.core import library
    from spotultra.core.discovery import draft
    from spotultra.core.model import spec as model_spec
    from spotultra.core.project import Project

    profile = {
        "tables": [
            {
                "name": "SalesOrder",
                "rows": 1000,
                "source": {"Name": "SalesOrder"},
                "times": [{"column": "OrderDate", "hours": {"0": 1000}}, {"column": "CreatedAt", "hours": {"8": 600, "15": 400}}],
                "columns": [
                    {"name": "OrderID", "type": "Int64", "distinct": 1000, "null": 0, "min": 1, "max": 1000},
                    {"name": "CustomerKey", "type": "Double", "distinct": 40, "null": 0, "min": 1, "max": 40},
                    {
                        "name": "StatusCode",
                        "type": "Text",
                        "distinct": 2,
                        "null": 0,
                        "maxlen": 3,
                        "values": [{"value": "OPN", "count": 700}, {"value": "CLS", "count": 300}],
                    },
                    {"name": "Amount", "type": "Double", "distinct": 900, "null": 0, "min": 1.5, "max": 999.9},
                    {
                        "name": "OrderDate",
                        "type": "Text",
                        "distinct": 300,
                        "null": 0,
                        "min": "2024-01-03 00:00:00",
                        "max": "2025-06-30 00:00:00",
                        "parses_as": "datetime yyyy-MM-dd HH:mm:ss (100%)",
                    },
                    {
                        "name": "CreatedAt",
                        "type": "Text",
                        "distinct": 1000,
                        "null": 0,
                        "min": "2024-01-03 08:00:00",
                        "max": "2025-06-30 15:00:00",
                        "parses_as": "datetime yyyy-MM-dd HH:mm:ss (100%)",
                    },
                    {"name": "Note", "type": "Text", "distinct": 900, "null": 100},
                    {"name": "RegionKey", "type": "Int64", "distinct": 4, "null": 0, "min": 1, "max": 4},
                ],
            },
            {
                "name": "Customer",
                "rows": 40,
                "source": {"Name": "Customer"},
                "times": [],
                "columns": [
                    {"name": "CustomerKey", "type": "Int64", "distinct": 40, "null": 0, "min": 1, "max": 40},
                    {"name": "CustomerName", "type": "Text", "distinct": 40, "null": 0},
                    {"name": "ParentKey", "type": "Int64", "distinct": 5, "null": 36, "min": 1, "max": 5},
                    {"name": "RegionKey", "type": "Int64", "distinct": 4, "null": 2, "min": 1, "max": 4},
                ],
            },
            {
                "name": "Region",
                "rows": 4,
                "source": {"Name": "Region"},
                "times": [],
                "columns": [
                    {"name": "RegionKey", "type": "Int64", "distinct": 4, "null": 0, "min": 1, "max": 4},
                    {"name": "RegionName", "type": "Text", "distinct": 4, "null": 0},
                ],
            },
        ],
        "joins": [
            {"from": "Customer[RegionKey]", "to": "Region[RegionKey]"},
            {"from": "SalesOrder[CustomerKey]", "to": "Customer[CustomerKey]"},
            {"from": "SalesOrder[RegionKey]", "to": "Region[RegionKey]"},
            {"from": "Customer[ParentKey]", "to": "Customer[CustomerKey]", "sparse": 0.04},
            {"from": "Customer[RegionKey]", "to": "Customer[CustomerKey]"},
        ],
    }
    source = library.sources()["adls-parquet"]
    text = draft.model_yaml("Shop", profile, source, template_rules(), 100)
    assert "  Sales Order:\n    source: SalesOrder\n" in text
    assert "Order ID: {from: OrderID, type: int64, hidden: true}" in text
    assert "Customer Key: {from: CustomerKey, type: int64, hidden: true}" in text
    assert "Status Code: {from: StatusCode}  # codes: OPN (700), CLS (300); map with labels: {CODE: Label}" in text
    assert "Order Date: {from: OrderDate, type: date, format: 'yyyy-MM-dd HH:mm:ss'}" in text
    assert "Created At DateTime: {from: CreatedAt, type: datetime, format: 'yyyy-MM-dd HH:mm:ss'}" in text
    assert "Created At Date: {m: 'DateTime.Date([Created At DateTime])', type: date}" in text
    assert "Note: string" in text and "Amount: {type: double}" in text
    assert "#date(2024, 1, 1)" in text
    assert "  - Sales Order[Customer Key] -> Customer[Customer Key]\n" in text and "  - Sales Order[Region Key] -> Region[Region Key]\n" in text
    assert "  - Customer[Region Key] -> Region[Region Key] inactive  # second active path" in text
    self_join_note = "Possible parent–child relationship. Confirm from source documentation. Power BI has no self-relationships"
    assert f"  # - Customer[Parent Key] -> Customer[Customer Key]  # {self_join_note}; references 0.04 of the target's keys, under 0.1" in text
    assert f"  # - Customer[Region Key] -> Customer[Customer Key]  # {self_join_note}\n" in text
    assert "  - Sales Order[Order Date] -> Date[Date] inactive\n" in text and "  - Sales Order[Created At Date] -> Date[Date] inactive\n" in text
    assert "Source Freshness:" in text and "name: Source Refreshed UTC" in text
    path = tmp_path / "model.yaml"
    path.write_text(text, encoding=ENCODING)
    project = Project(project_dir, "Shop", "ws", {"template": "adls-parquet", "params": {"SourceUrl": "https://x.dfs.core.windows.net/c/p"}})
    model, _, messages, _ = model_spec.parse(path, model_source(project), rules=settings.rules(catalog_roots.catalog_root()))
    assert messages == [] and [t.name for t in model.tables][:3] == ["Sales Order", "Customer", "Region"] and len(model.relationships) == 5


@pytest.mark.parametrize(
    ("first", "last", "start", "end"),
    [
        ("1900-01-01", "2100-12-31", 1900, 2101),
        ("1899-12-31", "1900-12-31", 1900, 1901),
        ("9998-01-01", "9998-12-31", 9998, 9999),
        ("9999-01-01", "9999-12-31", 9999, 9999),
    ],
)
def test_draft_calendar_covers_supported_years(first, last, start, end):
    from datetime import date

    from spotultra.core.discovery import draft

    column = {"name": "Posted", "type": "Date", "min": first, "max": last}
    calendar = draft._calendar([{"rows": 2, "columns": [column]}], template_rules()["draft"], "en-US", "Date")
    expected_days = date(end, 12, 31).toordinal() - date(start, 1, 1).toordinal() + 1
    assert f"List.Dates(#date({start}, 1, 1), {expected_days}," in calendar


def test_draft_calendar_includes_small_history_and_forecast_tables():
    from datetime import date

    from spotultra.core import library
    from spotultra.core.discovery import draft

    tables = [
        {"name": "Sales", "rows": 1_000_000, "columns": [{"name": "Sold", "type": "Date", "min": "2024-01-01", "max": "2024-12-31"}]},
        {"name": "Forecast", "rows": 2, "columns": [{"name": "Due", "type": "Date", "min": "2027-03-01", "max": "2030-06-30"}]},
        {"name": "History", "rows": 1, "columns": [{"name": "Opened", "type": "DateTime", "min": "2017-04-15T10:00:00", "max": "2017-04-15T10:00:00"}]},
    ]
    model = draft.model_yaml("Sales forecast", {"tables": tables}, library.sources()["adls-parquet"], template_rules(), 100)
    expected_days = (date(2032, 1, 1) - date(2017, 1, 1)).days
    assert f"List.Dates(#date(2017, 1, 1), {expected_days}," in model


def test_draft_uses_configured_calendar_margins(monkeypatch):
    from datetime import date

    from spotultra import config, datafiles
    from spotultra.core.discovery import draft

    policy = config.data(*datafiles.DISCOVERY_PROFILE)["draft"]
    monkeypatch.setitem(policy, "calendar_margins", {"years_after": 3})
    column = {"name": "Parent", "null": 2, "type": "Date", "min": "2019-05-01", "max": "2022-08-01"}
    table = {"name": "Tree", "rows": 4, "columns": [column]}
    calendar = draft._calendar([table], template_rules()["draft"], "en-US", "Date")
    days = (date(2026, 1, 1) - date(2019, 1, 1)).days
    assert f"List.Dates(#date(2019, 1, 1), {days}," in calendar


@pytest.mark.parametrize(
    "column",
    [
        {"name": "Item", "type": "Text"},
        {"name": "Posted", "type": "Date", "min": None, "max": None},
        {"name": "Posted", "type": "DateTime", "min": "1899-01-01", "max": "2025-02-30"},
    ],
)
def test_draft_omits_calendar_without_usable_source_dates(column):
    import yaml

    from spotultra.core import library
    from spotultra.core.discovery import draft

    summary = {"tables": [{"name": "Items", "rows": 3, "columns": [column]}]}
    text = draft.model_yaml("Inventory", summary, library.sources()["adls-parquet"], template_rules(), 100)
    model = yaml.safe_load(text)
    assert "expressions" not in model
    assert set(model["tables"]) == {"Items", "Source Freshness"}
    assert column["name"] in " ".join(model["tables"]["Items"]["columns"])
    assert not model["relationships"]
    assert "activate the reporting date" not in text


@pytest.mark.parametrize("parent", ["gauge1", "gauge[1]"])
def test_draft_relationship_parses_to_original_parent_and_column(tmp_path, project_dir, parent):
    from spotultra.commands.shared.publish.navigation import model_source
    from spotultra.core import library
    from spotultra.core.discovery import draft
    from spotultra.core.model import spec
    from spotultra.core.project import Project

    source = {"template": "adls-parquet", "params": {"SourceUrl": "https://x.dfs.core.windows.net/c/p"}}
    tables = [
        {"name": table, "rows": 3, "columns": [{"name": col, "type": "Int64"}], "source": {"Name": table}}
        for table, col in (("samples", "parent"), (parent, "id"))
    ]
    summary = {"tables": tables, "joins": [library.profile_link(("samples", "parent"), (parent, "id"))]}
    path = tmp_path / "model.yaml"
    path.write_text(draft.model_yaml("Lab", summary, library.sources()[source["template"]], template_rules(), 100))
    project = Project(project_dir, "Lab", "ws", source)
    model, _, errors, _ = spec.parse(path, model_source(project), rules=settings.rules(catalog_roots.catalog_root()))
    assert not errors
    (edge,) = model.relationships
    assert (edge.from_table, edge.from_column, edge.to_table, edge.to_column) == ("samples", "parent", parent, "id")
