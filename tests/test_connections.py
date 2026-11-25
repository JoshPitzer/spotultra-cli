import pytest

from spotultra.core import connections
from spotultra.core.library import spec_keys
from spotultra.core.project import PROJECT_FILE
from spotultra.exchange import layout

MEMBERS = layout.names()["members"]
KEYS = spec_keys()[PROJECT_FILE]
REASONS = {key: layout.texts()["refusals"][name] for key, name in layout.texts()["bind_reasons"].items()}
SIGNED = layout.names()["single_sign_on"]
PUBLISHED = {"type": "AnalysisServices", "path": "powerbi://api.powerbi.com/v1.0/myorg/Sales%20Workspace;Sales Model"}
SOURCES = [
    {"type": "SQL", "path": "srv.database.windows.net;Sales"},
    {"type": "Snowflake", "path": "acme.snowflakecomputing.com;WH"},
    {"type": "Web", "path": "https://api.example/v1"},
    {"type": "AzureDataLakeStorage", "path": "https://acct.dfs.core.windows.net/silver/orders/"},
    {"type": "Extension", "path": '{"kind":"Vendor","path":"a/b"}'},
]


def _source(details, sid="ds"):
    return {"id": sid, "connectivityType": "PersonalCloud", "connectionDetails": details}


def _conn(cid, kind, path, connectivity="ShareableCloud", name=None):
    return {"id": cid, "displayName": name or cid, "connectivityType": connectivity, "connectionDetails": {"type": kind, "path": path}}


def _entry(details, cid):
    return {KEYS["connection_type"]: details["type"], KEYS["connection_path"]: details["path"], KEYS["connection_guid"]: cid}


def _match(sources, found, entries=(), preferred=None, recorded=()):
    listed = [_source(d, f"ds{n}") for n, d in enumerate(sources)]
    return connections.match(listed, found, list(entries), preferred, members=MEMBERS, keys=KEYS, reasons=REASONS, signed=SIGNED, recorded=tuple(recorded))


@pytest.mark.parametrize("details", SOURCES)
def test_a_data_source_matches_the_one_connection_of_its_type_and_path(details):
    found = [_conn("c", details["type"], details["path"], "PersonalCloud"), _conn("o", details["type"], "other"), _conn("t", "Other", details["path"])]
    [m] = _match([details], found)
    assert (m.connection_id, m.type, m.path, m.connectivity) == ("c", details["type"], details["path"], "PersonalCloud")


@pytest.mark.parametrize(
    ("details", "listed"),
    [
        (SOURCES[3], "https://ACCT.dfs.core.windows.net/silver/orders"),
        (SOURCES[2], "https://API.example/v1/"),
        (SOURCES[0], "SRV.database.windows.net;sales"),
    ],
)
def test_case_and_a_trailing_slash_do_not_keep_a_path_from_matching(details, listed):
    [m] = _match([details], [_conn("c", details["type"], listed)])
    assert (m.connection_id, m.path) == ("c", details["path"])


def test_the_type_must_be_equal():
    [m] = _match([SOURCES[0]], [_conn("c", "Sql", SOURCES[0]["path"])])
    assert m.connection_id is None and m.reason == REASONS["no_match"]


def test_a_cloud_and_a_gateway_connection_both_matching_ask_for_the_guid():
    details = SOURCES[1]
    found = [_conn("cloud", details["type"], details["path"]), _conn("gateway", details["type"], details["path"], "OnPremisesGateway")]
    [m] = _match([details], found)
    assert m.connection_id is None and "cloud\ngateway" in m.reason and "`connections`" in m.reason


def test_a_data_source_with_no_matching_connection_asks_for_the_guid():
    [m] = _match([SOURCES[4]], [_conn("c", "Extension", "elsewhere")])
    assert (m.connection_id, m.type, m.path) == (None, SOURCES[4]["type"], SOURCES[4]["path"]) and "GUID" in m.reason


def test_each_data_source_binds_the_connection_its_entry_names_without_matching():
    found = [_conn(f"c{n}", "Unrelated", "elsewhere", "PersonalCloud" if n % 2 else "ShareableCloud") for n in range(len(SOURCES))]
    entries = [_entry(d, f"c{n}") for n, d in reversed(list(enumerate(SOURCES)))]
    matched = _match(SOURCES, found, entries)
    assert [(m.connection_id, m.type, m.path) for m in matched] == [(f"c{n}", d["type"], d["path"]) for n, d in enumerate(SOURCES)]
    assert [m.connectivity for m in matched] == [c["connectivityType"] for c in found]


def test_an_entry_binds_only_the_data_source_whose_type_and_path_it_holds():
    entries = [_entry({**SOURCES[3], "path": "https://acct.dfs.core.windows.net/silver/other/"}, "c")]
    [m] = _match([SOURCES[3]], [_conn("c", "Unrelated", "elsewhere")], entries)
    assert m.connection_id is None and m.reason == REASONS["no_match"]


def test_case_and_a_trailing_slash_do_not_keep_an_entry_from_matching():
    entries = [_entry({**SOURCES[3], "path": SOURCES[3]["path"].rstrip("/").upper()}, "c")]
    [m] = _match([SOURCES[3]], [_conn("c", "Unrelated", "elsewhere")], entries)
    assert (m.connection_id, m.path) == ("c", SOURCES[3]["path"])


def test_the_single_connection_binds_a_model_with_one_data_source():
    [m] = _match([SOURCES[2]], [_conn("c", "Unrelated", "elsewhere")], preferred="c")
    assert (m.connection_id, m.type, m.path) == ("c", SOURCES[2]["type"], SOURCES[2]["path"])


def test_an_entry_comes_before_the_single_connection():
    [m] = _match([SOURCES[2]], [_conn("c", "Unrelated", "x"), _conn("e", "Unrelated", "y")], [_entry(SOURCES[2], "e")], preferred="c")
    assert m.connection_id == "e"


def test_the_single_connection_is_ignored_for_a_model_with_several_data_sources():
    found = [_conn("c", "Unrelated", "elsewhere"), _conn("w", SOURCES[2]["type"], SOURCES[2]["path"])]
    first, second = _match(SOURCES[1:3], found, preferred="c")
    assert first.connection_id is None and first.reason == REASONS["no_match"] and second.connection_id == "w"


def test_each_data_source_binds_the_connection_the_catalog_records_among_several_on_its_path():
    crm, erp = SOURCES[3], {**SOURCES[3], "path": "https://acct.dfs.core.windows.net/silver/erp/"}
    found = [
        _conn("shared-crm", crm["type"], crm["path"].rstrip("/")),
        _conn("personal-crm", crm["type"], crm["path"], "PersonalCloud"),
        _conn("shared-erp", erp["type"], erp["path"].rstrip("/")),
        _conn("personal-erp", erp["type"], erp["path"], "PersonalCloud"),
    ]
    assert [m.connection_id for m in _match([crm, erp], found, recorded=("shared-crm", "shared-erp"))] == ["shared-crm", "shared-erp"]
    assert [m.connection_id for m in _match([crm, erp], found)] == [None, None]


def test_two_recorded_connections_on_one_path_still_ask_for_the_guid():
    details = SOURCES[1]
    found = [
        _conn("a", details["type"], details["path"]),
        _conn("b", details["type"], details["path"]),
        _conn("p", details["type"], details["path"], "PersonalCloud"),
    ]
    [m] = _match([details], found, recorded=("a", "b"))
    assert m.connection_id is None and "a\nb" in m.reason and "\np" not in m.reason


@pytest.mark.parametrize(("entries", "preferred"), [([_entry(SOURCES[0], "gone")], None), ([], "gone")])
def test_a_named_connection_the_tenant_does_not_list_is_refused(entries, preferred):
    [m] = _match([SOURCES[0]], [_conn("a", SOURCES[0]["type"], SOURCES[0]["path"])], entries, preferred)
    assert m.connection_id is None and m.reason == REASONS["named_unlisted"].format(connection="gone")


def test_a_published_semantic_model_the_service_connected_by_single_sign_on_is_left_as_it_is():
    [kept] = _match([PUBLISHED], [_conn("c", "SQL", "srv;db")])
    assert (kept.connection_id, kept.connectivity, kept.reason) == (None, "PersonalCloud", REASONS["single_sign_on"])


def test_a_connection_named_for_the_published_semantic_model_is_bound_as_named():
    [bound] = _match([PUBLISHED], [_conn("c", PUBLISHED["type"], PUBLISHED["path"])], [_entry(PUBLISHED, "c")])
    assert bound.connection_id == "c"


@pytest.mark.parametrize(
    "item",
    [
        {"id": "ds", "connectivityType": "Automatic", "connectionDetails": PUBLISHED},
        _source({"type": "AnalysisServices", "path": "asazure://westus.asazure.windows.net/server;Sales"}),
        _source({"type": "SQL", "path": "powerbi://api.powerbi.com/v1.0/myorg/Sales%20Workspace"}),
    ],
)
def test_only_a_single_sign_on_connection_to_a_published_semantic_model_is_left_as_it_is(item):
    [m] = connections.match([item], [], [], None, members=MEMBERS, keys=KEYS, reasons=REASONS, signed=SIGNED)
    assert m.connection_id is None and m.connectivity is None and m.reason == REASONS["no_match"]
