import textwrap

import pytest
from exchange_test_support import replay

from spotultra.commands.develop import ship
from spotultra.commands.shared import state
from spotultra.commands.shared.publish import loading
from spotultra.commands.shared.session import opening
from spotultra.core.model import policy

SQL = {"type": "SQL", "path": "s.database.windows.net;d"}
CONNECTION = "00000000-0000-4000-8000-0000000000c1"
POLICY_MODEL = """
name: Shop
tables:
  Customer:
    m: '#table(type table [Id = number, Segment = text], {{1, "A"}})'
    columns:
      Id: int64 hidden
      Segment: string
  Order:
    m: |
      let
          Rows = #table(type table [Id = number, CustomerId = number, Amount = number, Shipped = datetime], {})
      in
          Table.SelectRows(Rows, each [Shipped] >= RangeStart and [Shipped] < RangeEnd)
    refresh_policy: {rolling_window: {granularity: year, periods: 5}, incremental: {granularity: day, periods: 10}}
    columns:
      Id: int64
      CustomerId: int64 hidden
      Amount: decimal
      Shipped: datetime
measures:
  - {name: Revenue, expr: "SUM(Order[Amount])"}
relationships:
  - Order[CustomerId] -> Customer[Id]
"""


@pytest.fixture
def served(project_dir, tenant):
    tenant.query = lambda query: [{"x": 1}]
    tenant.data_sources = [{"datasourceType": "Sql", "connectionDetails": {"server": "s.database.windows.net", "database": "d"}, "datasourceId": "x"}]
    tenant.item_connections = [{"id": "x", "connectivityType": "PersonalCloud", "connectionDetails": SQL}]
    tenant.connections = [{"id": CONNECTION, "displayName": "c", "connectivityType": "ShareableCloud", "connectionDetails": SQL}]
    tenant.model = {"name": "Shop"}
    (project_dir / "model.yaml").write_text(textwrap.dedent(POLICY_MODEL))
    tenant.refresh_requests = []
    original = tenant._run

    def run(tool, step, arguments, folder, work, run_id):
        if tool == "refresh_model":
            tenant.refresh_requests.append({k: v for k, v in arguments.items() if k == "full_tables"} or None)
        return original(tool, step, arguments, folder, work, run_id)

    tenant._run = run
    return tenant


def _ship(tenant, project_dir):
    return replay(tenant, project_dir, lambda project, work: ship.run(project, work, until="model"))


def _edit(project_dir, old: str, new: str) -> None:
    path = project_dir / "model.yaml"
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


def _recorded(project_dir) -> dict:
    return state.item(opening.open_project(project_dir), "semantic_model").get("policy_tables")


def test_the_first_ship_records_each_policy_tables_fingerprint_and_asks_no_full_refresh(project_dir, served):
    result = _ship(served, project_dir)
    assert served.refresh_requests == [None]
    assert "full_refresh" not in result["model"]
    assert set(_recorded(project_dir)) == {"Order"}


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('{name: Revenue, expr: "SUM(Order[Amount])"}', '{name: Revenue, expr: "SUM(Order[Amount]) * 1"}'),
        ("periods: 5}", "periods: 4}"),
        ("granularity: day, periods: 10", "granularity: month, periods: 2"),
        ("      Segment: string\n", "      Segment: {type: string, desc: The segment.}\n"),
    ],
    ids=["measure", "rolling window", "incremental granularity", "another table"],
)
def test_a_change_that_leaves_the_policy_tables_columns_and_query_alone_asks_no_full_refresh(project_dir, served, old, new):
    _ship(served, project_dir)
    before = _recorded(project_dir)
    _edit(project_dir, old, new)
    result = _ship(served, project_dir)
    assert served.refresh_requests == [None, None]
    assert "full_refresh" not in result["model"]
    assert _recorded(project_dir) == before


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("      Shipped: datetime\n", "      Shipped: datetime\n      Status: string\n"),
        ("Shipped = datetime], {})", "Shipped = datetime, Status = text], {})"),
        ("      Amount: decimal\n", "      Amount: double\n"),
    ],
    ids=["a column added", "the query changed", "a column retyped"],
)
def test_a_change_to_a_policy_tables_columns_or_query_asks_its_full_refresh_and_records_the_new_fingerprint(project_dir, served, old, new):
    _ship(served, project_dir)
    before = _recorded(project_dir)
    _edit(project_dir, old, new)
    result = _ship(served, project_dir)
    assert served.refresh_requests == [None, {"full_tables": ["Order"]}]
    assert result["model"]["full_refresh"] == ["Order"]
    assert _recorded(project_dir)["Order"] != before["Order"]


def test_after_a_failed_refresh_the_full_refresh_is_asked_again(project_dir, served):
    _ship(served, project_dir)
    before = _recorded(project_dir)
    _edit(project_dir, "      Amount: decimal\n", "      Amount: double\n")
    served.refresh_status = "Failed"
    _ship(served, project_dir)
    assert _recorded(project_dir) == before
    served.refresh_status = "Completed"
    result = _ship(served, project_dir)
    assert served.refresh_requests[-2:] == [{"full_tables": ["Order"]}, {"full_tables": ["Order"]}]
    assert result["model"]["full_refresh"] == ["Order"]


def test_a_newly_created_item_asks_no_full_refresh(project_dir, served):
    _ship(served, project_dir)
    _edit(project_dir, "      Amount: decimal\n", "      Amount: double\n")
    served.items.clear()
    state.record(opening.open_project(project_dir), "semantic_model", item_id=None)
    result = _ship(served, project_dir)
    assert served.refresh_requests[-1] is None
    assert "full_refresh" not in result["model"]


def test_policy_fingerprints_cover_the_tables_with_a_policy(project_dir):
    (project_dir / "model.yaml").write_text(textwrap.dedent(POLICY_MODEL))
    model, _ = loading.load_model(opening.open_project(project_dir))
    assert set(policy.fingerprints(model)) == {"Order"}
