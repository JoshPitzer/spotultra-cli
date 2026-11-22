import pytest

from spotultra.core import connections
from spotultra.exchange import layout

FORMATS = {"AzureDataLakeStorage": "https://{server}{path}", "Sql": "{server};{database}"}
IGNORE = [",1433"]
ADLS = {"datasourceType": "AzureDataLakeStorage", "connectionDetails": {"server": "acct.dfs.core.windows.net", "path": "/silver/orders/"}}
MEMBERS = layout.names()["members"]
REASONS = {key: layout.texts()["refusals"][name] for key, name in layout.texts()["bind_reasons"].items()}
SQL = {"datasourceType": "Sql", "connectionDetails": {"server": "srv.database.windows.net", "database": "Sales"}}


def _conn(cid, kind, path, connectivity="ShareableCloud", name=None):
    return {"id": cid, "displayName": name or cid, "connectivityType": connectivity, "connectionDetails": {"type": kind, "path": path}}


def test_matches_adls_ignoring_trailing_slash_and_case():
    [m] = connections.match(
        [ADLS], [_conn("c1", "AzureDataLakeStorage", "https://ACCT.dfs.core.windows.net/silver/orders")], FORMATS, IGNORE, members=MEMBERS, reasons=REASONS
    )
    assert (m.connection_id, m.path) == ("c1", "https://acct.dfs.core.windows.net/silver/orders/")


def test_matches_sql_ignoring_default_port():
    [m] = connections.match([SQL], [_conn("c2", "Sql", "srv.database.windows.net,1433;Sales")], FORMATS, IGNORE, members=MEMBERS, reasons=REASONS)
    assert m.connection_id == "c2"


def test_unmatched_source_is_reported_not_created():
    [m] = connections.match(
        [ADLS],
        [_conn("c1", "AzureDataLakeStorage", "https://acct.dfs.core.windows.net/silver/orders/Account")],
        FORMATS,
        IGNORE,
        members=MEMBERS,
        reasons=REASONS,
    )
    assert m.connection_id is None and "name the GUID" in m.reason


def test_prefers_shared_over_personal():
    found = [
        _conn("p", "AzureDataLakeStorage", "https://acct.dfs.core.windows.net/silver/orders/", "PersonalCloud"),
        _conn("s", "AzureDataLakeStorage", "https://acct.dfs.core.windows.net/silver/orders"),
    ]
    assert connections.match([ADLS], found, FORMATS, IGNORE, members=MEMBERS, reasons=REASONS)[0].connection_id == "s"


def test_ambiguity_needs_explicit_choice():
    found = [
        _conn("a", "AzureDataLakeStorage", "https://acct.dfs.core.windows.net/silver/orders"),
        _conn("b", "AzureDataLakeStorage", "https://acct.dfs.core.windows.net/silver/orders/"),
    ]
    assert "several connections match" in connections.match([ADLS], found, FORMATS, IGNORE, members=MEMBERS, reasons=REASONS)[0].reason
    assert connections.match([ADLS], found, FORMATS, IGNORE, preferred="b", members=MEMBERS, reasons=REASONS)[0].connection_id == "b"


def test_unknown_source_type_is_reported():
    [m] = connections.match([{"datasourceType": "Extension", "connectionDetails": {"kind": "X"}}], [], FORMATS, IGNORE, members=MEMBERS, reasons=REASONS)
    assert m.connection_id is None and "Extension" in m.reason and "GUID" in m.reason


UNFORMATTED = [
    ({"datasourceType": "Extension", "connectionDetails": {"kind": "Vendor", "path": "a/b"}}, _conn("x", "Vendor", "a/b")),
    ({"datasourceType": "Web", "connectionDetails": {"url": "https://api.example/v1"}}, _conn("x", "Web", "https://api.example/v1", "PersonalCloud")),
    ({"datasourceType": "Oracle", "connectionDetails": {"server": "db1:1521/orcl"}}, _conn("x", "Oracle", "db1:1521/orcl", "OnPremisesGateway")),
]


@pytest.mark.parametrize(("source", "named"), UNFORMATTED)
def test_a_named_connection_is_bound_without_a_path_format(source, named):
    [m] = connections.match([source], [named], FORMATS, IGNORE, preferred="x", members=MEMBERS, reasons=REASONS)
    details = named["connectionDetails"]
    assert (m.connection_id, m.type, m.path, m.connectivity) == ("x", details["type"], details["path"], named["connectivityType"])


@pytest.mark.parametrize(("source", "named"), UNFORMATTED)
def test_a_source_with_no_path_format_and_no_named_connection_asks_for_the_guid(source, named):
    [m] = connections.match([source], [named], FORMATS, IGNORE, members=MEMBERS, reasons=REASONS)
    assert m.connection_id is None and source["datasourceType"] in m.reason and "GUID" in m.reason


@pytest.mark.parametrize(
    ("source", "found"),
    [
        (ADLS, [_conn("a", "AzureDataLakeStorage", "https://acct.dfs.core.windows.net/silver/orders"), _conn("b", "AzureDataLakeStorage", "https://x/y")]),
        (SQL, [_conn("a", "Sql", "srv.database.windows.net;Sales"), _conn("b", "Sql", "other.database.windows.net;Sales")]),
        (ADLS, [_conn("b", "AzureDataLakeStorage", "https://ACCT.dfs.core.windows.net/Silver/Orders")]),
    ],
)
def test_a_named_connection_is_bound_to_the_data_source_as_the_service_reports_it(source, found):
    [m] = connections.match([source], found, FORMATS, IGNORE, preferred="b", members=MEMBERS, reasons=REASONS)
    assert (m.connection_id, m.type, m.path) == ("b", source["datasourceType"], connections.source_path(source, FORMATS))


def test_a_named_connection_the_tenant_does_not_list_is_refused():
    found = [_conn("a", "AzureDataLakeStorage", "https://acct.dfs.core.windows.net/silver/orders")]
    [m] = connections.match([ADLS], found, FORMATS, IGNORE, preferred="gone", members=MEMBERS, reasons=REASONS)
    assert m.connection_id is None and "gone" in m.reason and "GUID" in m.reason
