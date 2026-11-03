import textwrap
from pathlib import Path

import pytest

MODEL = """
name: Shop
expressions:
  Root: '"https://example.invalid/data" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]'
tables:
  Customer:
    m: '#table(type table [Id = number, Segment = text, SegmentSort = number], {{1, "A", 1}})'
    columns:
      Id: int64 hidden
      Segment: {type: string, sort_by: SegmentSort}
      SegmentSort: int64 hidden
  Order:
    m: '#table(type table [Id = number, CustomerId = number, Amount = number, Shipped = date], {})'
    columns:
      Id: int64
      CustomerId: int64 hidden
      Amount: decimal
      Shipped: date
measures:
  - {name: Revenue, expr: "SUM(Order[Amount])", format: "\\\\$#,0", folder: Sales}
  - {name: Orders, expr: "COUNTROWS(Order)"}
relationships:
  - Order[CustomerId] -> Customer[Id]
"""

REPORT = """
name: Shop Report
banner: Revenue
pages:
  - name: Overview
    filters: ["Customer[Segment] in A, B"]
    rows:
      - slicers: ['Order[Shipped]', 'Customer[Segment] "Segment"']
      - cards: [Revenue, {Orders: Order count}]
      - visuals:
          - bar: Revenue by segment
            category: Customer[Segment]
            values: [Revenue]
            sort: Revenue desc
          - table: Orders
            values: Order[Id], Revenue
            filters: ["Order[Id] not in 0"]
            width: 2
  - name: Detail
    drillthrough: Customer[Segment]
    hidden: true
    rows:
      - visuals:
          - matrix: Heat
            rows: Customer[Segment]
            values: [Orders]
            heatmap: true
"""


@pytest.fixture
def project_dir(tmp_path: Path) -> Path:
    (tmp_path / "spotultra.yaml").write_text("name: Shop\nworkspace: Test\n")
    (tmp_path / "model.yaml").write_text(textwrap.dedent(MODEL))
    (tmp_path / "report.yaml").write_text(textwrap.dedent(REPORT))
    return tmp_path
