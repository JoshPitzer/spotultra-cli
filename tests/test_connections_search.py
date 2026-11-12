from spotultra.cli import parser as cli_parser
from spotultra.cli import reference as cli_reference
from spotultra.commands.shared import connect
from spotultra.commands.sources import connections as connections_cmd

TENANT = [
    {
        "id": "1",
        "displayName": "HF-CRM",
        "connectivityType": "ShareableCloud",
        "connectionDetails": {"type": "SQL", "path": "hf.database.windows.net,1433;Halverson_Filtration_CRM"},
    },
    {
        "id": "2",
        "displayName": "https://lake.dfs.core.windows.net/silver/crm",
        "connectivityType": "ShareableCloud",
        "connectionDetails": {"type": "AzureDataLakeStorage", "path": "https://lake.dfs.core.windows.net/silver/crm"},
    },
    {
        "id": "3",
        "displayName": "https://lake.dfs.core.windows.net/silver/hr",
        "connectivityType": "ShareableCloud",
        "connectionDetails": {"type": "AzureDataLakeStorage", "path": "https://lake.dfs.core.windows.net/silver/hr"},
    },
    {"id": "4", "displayName": "CRM gateway", "connectivityType": "OnPremisesGateway", "connectionDetails": {"type": "SQL", "path": "onprem;crm"}},
    {
        "id": "5",
        "displayName": "Warehouse",
        "connectivityType": "ShareableCloud",
        "connectionDetails": {"type": "SQL", "server": "wh.database.windows.net", "database": "Sales"},
    },
]


def _stub(monkeypatch):
    pages = [TENANT[:2], TENANT[2:]]
    monkeypatch.setattr(connect.fabric, "iter_connections", lambda: (c for page in pages for c in page))


def ids(rows):
    return [r["id"] for r in rows]


def test_search_by_name(monkeypatch):
    _stub(monkeypatch)
    assert ids(connections_cmd.run(name="crm")) == ["1", "2"]
    assert ids(connections_cmd.run(name="HF-")) == ["1"]
    assert ids(connections_cmd.run(name="nothing")) == []


def test_search_by_name_and_type(monkeypatch):
    _stub(monkeypatch)
    assert ids(connections_cmd.run(name="crm", kind="sql")) == ["1"]
    assert ids(connections_cmd.run(name="crm", kind="AzureDataLakeStorage")) == ["2"]
    assert ids(connections_cmd.run(kind="SQL")) == ["1", "5"]


def test_search_by_connection_details(monkeypatch):
    _stub(monkeypatch)
    assert ids(connections_cmd.run(details="silver/crm")) == ["2"]
    assert ids(connections_cmd.run(details="Halverson_Filtration_CRM")) == ["1"]
    assert ids(connections_cmd.run(details="wh.database.windows.net")) == ["5"]
    assert ids(connections_cmd.run(details="Sales")) == ["5"]
    assert ids(connections_cmd.run(details="sql")) == []
    assert ids(connections_cmd.run()) == ["1", "2", "3", "5"]
    assert connections_cmd.run(details="silver/crm")[0] == {
        "name": TENANT[1]["displayName"],
        "type": "AzureDataLakeStorage",
        "path": TENANT[1]["connectionDetails"]["path"],
        "id": "2",
    }


def test_cli_parses_the_three_searches():
    args = cli_parser.build().parse_args(["connections", "--name", "crm", "--type", "SQL", "--details", "silver"])
    assert (args.name, args.type, args.details, args.model) == ("crm", "SQL", "silver", None)
    assert cli_parser.build().parse_args(["connections"]).name is None
    assert "--name" in cli_reference.text() and "--details" in cli_reference.text()
