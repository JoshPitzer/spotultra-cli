import pytest

from spotultra.core import mcode

FREE = [
    ('Source{[Schema = "dbo", Item = "Orders"]}[Data]', {"Source"}),
    ('Source{[Name = "Orders"]}[Content]', {"Source"}),
    ("Sql.Database(Server, Database)", {"Sql.Database", "Server", "Database"}),
    ('#"Source"{0}', {"Source"}),
    ("let a = b = Source in a", {"b", "Source"}),
    ("let A = Source, B = let Source = 1 in Source in B", {"Source"}),
    ('let T = Table.AddColumn(X, "n", (r) => r[A] + Source) in T', {"Table.AddColumn", "X", "Source"}),
    ("(x as number, optional y as text) as number => x + y + Source", {"Source"}),
]
BOUND = [
    "let Source = Table.FromRows({{1}}) in Source",
    'let #"Source" = 1 in #"Source"',
    "let a = 1, Source = a in Source",
    "(Source) => Source",
    "[Source = 1, B = Source]",
    "Table.SelectRows(T, each [Source] > 1)",
    "T[Source]",
    "T[[Source], [Other]]",
    "Source.Name",
    '// Source\n"Source" & x /* Source */',
    'let x = "a ""Source"" b" in x',
    "let a = let b = 1, c = 2 in b + c, d = a in d",
]


@pytest.mark.parametrize(("m", "names"), FREE)
def test_references_name_what_the_m_reads_from_outside(m, names):
    assert mcode.references(m) >= names


@pytest.mark.parametrize("m", BOUND)
def test_a_name_the_m_binds_quotes_comments_or_accesses_as_a_field_is_not_a_reference(m):
    assert "Source" not in mcode.references(m)


def test_a_let_variable_is_local_to_its_own_let_and_the_rest_stays_free():
    assert mcode.references("let a = let b = 1, c = 2 in b + c, d = a in d + e") == {"e"}
    assert mcode.references("List.Transform({1..5}, each _ * 2)") == {"List.Transform"}
