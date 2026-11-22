from spotultra.core import connections

FORMATS = {"AzureDataLakeStorage": "https://{server}{path}", "Sql": "{server};{database}"}
IGNORE = [",1433"]
ADLS = {"datasourceType": "AzureDataLakeStorage", "connectionDetails": {"server": "acct.dfs.core.windows.net", "path": "/silver/orders/"}}
SQL = {"datasourceType": "Sql", "connectionDetails": {"server": "srv.database.windows.net", "database": "Sales"}}


def _conn(cid, kind, path, connectivity="ShareableCloud", name=None):
    return {"id": cid, "displayName": name or cid, "connectivityType": connectivity, "connectionDetails": {"type": kind, "path": path}}


def test_matches_adls_ignoring_trailing_slash_and_case():
    [m] = connections.match([ADLS], [_conn("c1", "AzureDataLakeStorage", "https://ACCT.dfs.core.windows.net/silver/orders")], FORMATS, IGNORE, id_member="id")
    assert (m.connection_id, m.path) == ("c1", "https://acct.dfs.core.windows.net/silver/orders/")


def test_matches_sql_ignoring_default_port():
    [m] = connections.match([SQL], [_conn("c2", "Sql", "srv.database.windows.net,1433;Sales")], FORMATS, IGNORE, id_member="id")
    assert m.connection_id == "c2"


def test_unmatched_source_is_reported_not_created():
    [m] = connections.match(
        [ADLS], [_conn("c1", "AzureDataLakeStorage", "https://acct.dfs.core.windows.net/silver/orders/Account")], FORMATS, IGNORE, id_member="id"
    )
    assert m.connection_id is None and "no existing connection" in m.reason


def test_prefers_shared_over_personal():
    found = [
        _conn("p", "AzureDataLakeStorage", "https://acct.dfs.core.windows.net/silver/orders/", "PersonalCloud"),
        _conn("s", "AzureDataLakeStorage", "https://acct.dfs.core.windows.net/silver/orders"),
    ]
    assert connections.match([ADLS], found, FORMATS, IGNORE, id_member="id")[0].connection_id == "s"


def test_ambiguity_needs_explicit_choice():
    found = [
        _conn("a", "AzureDataLakeStorage", "https://acct.dfs.core.windows.net/silver/orders"),
        _conn("b", "AzureDataLakeStorage", "https://acct.dfs.core.windows.net/silver/orders/"),
    ]
    assert "several connections match" in connections.match([ADLS], found, FORMATS, IGNORE, id_member="id")[0].reason
    assert connections.match([ADLS], found, FORMATS, IGNORE, preferred="b", id_member="id")[0].connection_id == "b"


def test_unknown_source_type_is_reported():
    [m] = connections.match([{"datasourceType": "Extension", "connectionDetails": {"kind": "X"}}], [], FORMATS, IGNORE, id_member="id")
    assert "no connection path format for Extension" in m.reason
