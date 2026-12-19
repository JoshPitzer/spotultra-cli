"""Check DAX and Power Query quoting with generated data, without executing it."""

import random
import sys
from contextlib import nullcontext

smoke = sys.argv[1:] == ["--smoke"]
if not smoke:
    import atheris

with nullcontext() if smoke else atheris.instrument_imports(include=["spotultra"]):
    from spotultra import config, datafiles
    from spotultra.core import dax, mcode

M_SYNTAX = config.data(*datafiles.PROJECT_SPEC_KEYS)["source"]["syntax"]


def check_expression(data: bytes) -> None:
    value = data.decode("utf-8", errors="replace")
    middle = len(value) // 2
    table, column = "Table" + value[:middle], "Column" + value[middle:]
    expression = dax.column(table, column) + " = " + dax.string(value)
    parsed = dax.references(expression, [])
    assert parsed["qualified"] == [(table, column)]
    assert parsed["bare"] == []
    assert parsed["strings"] == {value}
    assert "".join(token for _, _, token in dax.tokens(expression)) == expression

    # A quoted M literal must not introduce a free variable or a placeholder.
    literal = mcode.text(value)
    assert not mcode.references(literal)
    assert not mcode.bare_placeholders(literal, M_SYNTAX)


if __name__ == "__main__":
    for example in ("", "Sales' 24", 'Total] "USD"', "α\n山", "#(lf)", "a/*b*/c", "{{parameter}}"):
        check_expression(example.encode())
    if smoke:
        rng = random.Random(42)
        for _ in range(10000):
            check_expression(rng.randbytes(rng.randrange(257)))
        print("10,000 expression round trips passed")
    else:
        atheris.Setup(sys.argv, check_expression)
        atheris.Fuzz()
