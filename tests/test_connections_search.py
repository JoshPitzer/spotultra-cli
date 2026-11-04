from spotultra import cli
from spotultra.commands import connect, operate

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
    assert ids(operate.connections(name="crm")) == ["1", "2"]
    assert ids(operate.connections(name="HF-")) == ["1"]
    assert ids(operate.connections(name="nothing")) == []


def test_search_by_name_and_type(monkeypatch):
    _stub(monkeypatch)
    assert ids(operate.connections(name="crm", kind="sql")) == ["1"]
    assert ids(operate.connections(name="crm", kind="AzureDataLakeStorage")) == ["2"]
    assert ids(operate.connections(kind="SQL")) == ["1", "5"]


def test_search_by_connection_details(monkeypatch):
    _stub(monkeypatch)
    assert ids(operate.connections(details="silver/crm")) == ["2"]
    assert ids(operate.connections(details="Halverson_Filtration_CRM")) == ["1"]
    assert ids(operate.connections(details="wh.database.windows.net")) == ["5"]
    assert ids(operate.connections(details="Sales")) == ["5"]
    assert ids(operate.connections(details="sql")) == []
    assert ids(operate.connections()) == ["1", "2", "3", "5"]
    assert operate.connections(details="silver/crm")[0] == {
        "name": TENANT[1]["displayName"],
        "type": "AzureDataLakeStorage",
        "path": TENANT[1]["connectionDetails"]["path"],
        "id": "2",
    }


def test_cli_parses_the_three_searches():
    args = cli.parser().parse_args(["connections", "--name", "crm", "--type", "SQL", "--details", "silver"])
    assert (args.name, args.type, args.details, args.model) == ("crm", "SQL", "silver", None)
    assert cli.parser().parse_args(["connections"]).name is None
    assert "--name" in cli.reference() and "--details" in cli.reference()
