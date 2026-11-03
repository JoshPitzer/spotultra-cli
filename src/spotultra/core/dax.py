import re

from ..errors import SpecError

_SIMPLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_WORD = re.compile(r"[A-Za-z_][\w.]*|\d[\w.]*")
_VAR = re.compile(r"\bVAR\s+([A-Za-z_]\w*)\s*=", re.I)
_CLOSE = {'"': '"', "'": "'", "[": "]"}
KEYWORDS = {
    "year",
    "quarter",
    "month",
    "week",
    "day",
    "hour",
    "minute",
    "second",
    "asc",
    "desc",
    "skip",
    "dense",
    "abs",
    "rel",
    "both",
    "none",
    "oneway",
    "oneway_leftfilters",
    "oneway_rightfilters",
    "blanks",
    "keep",
    "defined",
    "first",
    "last",
}


def table(name: str) -> str:
    return "'" + name.replace("'", "''") + "'"


def column(table_name: str, column_name: str) -> str:
    return f"{table(table_name)}[{column_name.replace(']', ']]')}]"


def simple(name: str) -> bool:
    return bool(_SIMPLE.fullmatch(name))


def pieces(expr: str, tables: list[str]):
    spaced = sorted((t for t in tables if not _SIMPLE.fullmatch(t)), key=len, reverse=True)
    i = 0
    while i < len(expr):
        name = next((t for t in spaced if _spaced_at(expr, i, t)), None) if _starts_word(expr, i) else None
        kind, text = ("spaced", expr[i : i + len(name)]) if name else token_at(expr, i)
        yield kind, text
        i += len(text)


def tokens(expr: str):
    i = 0
    while i < len(expr):
        kind, text = token_at(expr, i)
        yield kind, i, text
        i += len(text)


def token_at(expr: str, i: int) -> tuple[str, str]:
    ch = expr[i]
    if ch in _CLOSE:
        j = _closing(expr, i + 1, _CLOSE[ch])
        if j is None:
            raise SpecError(f"unterminated {ch} in DAX starting at character {i + 1}: {expr[i : i + 40]}")
        return {'"': "string", "'": "quoted", "[": "bracket"}[ch], expr[i:j]
    if expr.startswith(("//", "--"), i):
        j = expr.find("\n", i)
        return "comment", expr[i : len(expr) if j < 0 else j]
    if expr.startswith("/*", i):
        j = expr.find("*/", i + 2)
        return "comment", expr[i : len(expr) if j < 0 else j + 2]
    match = _WORD.match(expr, i)
    if match:
        return "word", match.group(0)
    return "other", ch


def _closing(expr: str, j: int, close: str) -> int | None:
    while j < len(expr):
        if expr[j] == close:
            if expr[j + 1 : j + 2] == close:
                j += 2
                continue
            return j + 1
        j += 1
    return None


def _next_code(expr: str, j: int) -> str:
    while j < len(expr):
        if expr[j].isspace():
            j += 1
        elif expr.startswith(("//", "--", "/*"), j):
            j += len(token_at(expr, j)[1])
        else:
            return expr[j]
    return ""


def variables(expr: str) -> set[str]:
    code = " ".join(text for kind, _, text in tokens(expr) if kind in ("word", "other"))
    return {v.lower() for v in _VAR.findall(code)}


def quote_tables(expr: str, tables: list[str]) -> str:
    simple = {t.lower() for t in tables if _SIMPLE.fullmatch(t)}
    spaced = sorted((t for t in tables if not _SIMPLE.fullmatch(t)), key=len, reverse=True)
    declared = variables(_without_spaced(expr, spaced))
    out, i = [], 0
    while i < len(expr):
        name = next((t for t in spaced if _spaced_at(expr, i, t)), None) if _starts_word(expr, i) else None
        if name:
            out.append(table(expr[i : i + len(name)]))
            i += len(name)
            continue
        kind, text = token_at(expr, i)
        following = _next_code(expr, i + len(text)) if kind == "word" else ""
        lowered = text.lower()
        is_table = kind == "word" and lowered in simple and lowered not in declared and following in ("[", ")", ",")
        if is_table and (following == "[" or lowered not in KEYWORDS):
            text = table(text)
        out.append(text)
        i += len(token_at(expr, i)[1])
    return "".join(out)


def _starts_word(expr: str, i: int) -> bool:
    return (expr[i].isalpha() or expr[i] == "_") and (i == 0 or not (expr[i - 1].isalnum() or expr[i - 1] in "_.'\"["))


def _without_spaced(expr: str, spaced: list[str]) -> str:
    for name in spaced:
        expr = re.sub(re.escape(name), lambda m: table(m.group(0)), expr, flags=re.I) if "'" in name else expr
    return expr


def _spaced_at(expr: str, start: int, name: str) -> bool:
    end = start + len(name)
    return expr[start:end].lower() == name.lower() and not (end < len(expr) and (expr[end].isalnum() or expr[end] == "_"))


def skip_comments(expr: str) -> str:
    i = 0
    while i < len(expr):
        kind, text = token_at(expr, i)
        if kind != "comment" and not text.isspace():
            return expr[i:]
        i += len(text)
    return ""


def references(expr: str, tables: list[str]) -> dict:
    found = {"qualified": [], "bare": [], "strings": set()}
    spaced = sorted((t for t in tables if not _SIMPLE.fullmatch(t)), key=len, reverse=True)
    pending, i = None, 0
    while i < len(expr):
        name = next((t for t in spaced if _spaced_at(expr, i, t)), None) if _starts_word(expr, i) else None
        if name:
            pending = expr[i : i + len(name)] if _next_code(expr, i + len(name)) == "[" else None
            i += len(name)
            continue
        kind, text = token_at(expr, i)
        i += len(text)
        if kind == "comment" or (kind == "other" and text.isspace()):
            continue
        if kind == "string":
            found["strings"].add(text[1:-1].replace('""', '"'))
        if kind == "bracket":
            column = text[1:-1].replace("]]", "]")
            (found["qualified"].append((pending, column)) if pending is not None else found["bare"].append(column))
            pending = None
            continue
        if kind in ("word", "quoted") and _next_code(expr, i) == "[":
            pending = text[1:-1].replace("''", "'") if kind == "quoted" else text
            continue
        pending = None
    return found


def string(value: str) -> str:
    return '"' + str(value).replace('"', '""') + '"'


ESCAPES = (("\\", "\\"), ("\t", "t"))
SEPARATOR = "\t"
LONG = "\\L"
_UNESCAPE = {code: raw for raw, code in ESCAPES}
_ESCAPED = re.compile(r"\\(.)", re.S)


def _text(value: str) -> str:
    return f"UNICHAR({ord(value)})" if len(value) == 1 and ord(value) < 32 else string(value)


def escaped(expr: str, limit: int | None = None) -> str:
    chain = expr
    for raw, code in ESCAPES:
        chain = f"SUBSTITUTE({chain}, {_text(raw)}, {string(chr(92) + code)})"
    return chain if limit is None else f"IF(LEN({expr}) > {limit}, {string(LONG)}, {chain})"


def separator() -> str:
    return _text(SEPARATOR)


def joined(table_expr: str, item: str, order: str) -> str:
    return f"CONCATENATEX({table_expr}, {item}, {separator()}, {order}, ASC)"


def unescape(text: str) -> str:
    return _ESCAPED.sub(lambda m: _UNESCAPE.get(m.group(1), m.group(0)), text)


def split_joined(text: str | None) -> tuple[list[str], int]:
    parts = str(text).split(SEPARATOR) if text else []
    return [unescape(p) for p in parts if p != LONG], sum(p == LONG for p in parts)


def evaluate_union(rows: list[str]) -> str:
    return "EVALUATE " + (rows[0] if len(rows) == 1 else "UNION(\n" + ",\n".join(rows) + ")")


_FUNCTION_NAMES = """
abs accrint accrintm acos acosh acot acoth addcolumns addmissingitems all allcrossfiltered allexcept allnoblankrow
allselected amordegrc amorlinc and approximatedistinctcount asin asinh atan atanh average averagea averagex
beta.dist beta.inv bitand bitlshift bitor bitrshift bitxor blank calculate calculatetable calendar calendarauto
ceiling chisq.dist chisq.dist.rt chisq.inv chisq.inv.rt closingbalancemonth closingbalancequarter closingbalanceyear
coalesce collapse collapseall columnstatistics combin combina combinevalues concatenate concatenatex confidence.norm
confidence.t contains containsrow containsstring containsstringexact convert cos cosh cot coth count counta countax
countblank countrows countx coupdaybs coupdays coupdaysnc coupncd coupnum couppcd crossfilter crossjoin cumipmt
cumprinc currency currentgroup customdata datatable date dateadd datediff datesbetween datesinperiod datesmtd datesqtd
datesytd datevalue day db ddb degrees detailrows disc distinct distinctcount distinctcountnoblank divide dollarde
dollarfr duration earlier earliest edate effect endofmonth endofquarter endofyear eomonth error evaluateandlog even
exact except exp expand expandall expon.dist fact false filter filters find firstdate firstnonblank firstnonblankvalue
fixed floor format fv gcd generate generateall generateseries geomean geomeanx groupby hash hasonefilter hasonevalue
hour if if.eager iferror ignore index int intersect intrate ipmt isafter isblank iscrossfiltered isempty iserror iseven
isfiltered isinscope islogical isnontext isnumber iso.ceiling isodd isonorafter isselectedmeasure issubtotal istext
keepfilters keyworddata lastdate lastnonblank lastnonblankvalue lcm left len linest linestx ln log log10 lookupvalue
lower matchby max maxa maxx mduration median medianx mid min mina minute minx mod moving mround month nameof
naturalinnerjoin naturalleftouterjoin networkdays nextday nextmonth nextquarter nextyear nominal nonvisual norm.dist
norm.inv norm.s.dist norm.s.inv not now nper odd oddfprice oddfyield oddlprice oddlyield offset openingbalancemonth
openingbalancequarter openingbalanceyear or orderby parallelperiod partitionby path pathcontains pathitem pathitemreverse
pathlength pduration percentile.exc percentile.inc percentilex.exc percentilex.inc permut pi pmt poisson.dist power
ppmt previousday previousmonth previousquarter previousyear price pricedisc pricemat product productx pv quarter
quotient radians rand randbetween rank rank.eq rankx rate received related relatedtable removefilters replace rept
right rollup rollupaddissubtotal rollupgroup rolluppissubtotal round rounddown roundup row rownumber rri sameperiodlastyear
sample sampleaxiswithlocalminmax search second selectcolumns selectedmeasure selectedmeasureformatstring
selectedmeasurename selectedvalue sign sin sinh sln sqrt sqrtpi startofmonth startofquarter startofyear stdev.p
stdev.s stdevx.p stdevx.s substitute substitutewithindex sum summarize summarizecolumns sumx switch syd t.dist
t.dist.2t t.dist.rt t.inv t.inv.2t tan tanh tbilleq tbillprice tbillyield time timevalue tocsv today tojson topn
topnperlevel topnskip totalmtd totalqtd totalytd treatas trim true trunc union unichar unicode upper userculture
userelationship username userobjectid userprincipalname utcnow utctoday value values var.p var.s varx.p varx.s vdb
weekday weeknum window xirr xnpv year yearfrac yield yielddisc yieldmat
"""
_KEYWORD_NAMES = """
define evaluate measure column table var return order by start at asc desc in not mparameter datatable integer double
string boolean currency datetime null blank true false skip dense both none oneway abs rel keep first last
id status
"""
RESERVED = frozenset(_FUNCTION_NAMES.split()) | frozenset(_KEYWORD_NAMES.split())


def reserved_variables(expr: str) -> list[str]:
    code = " ".join(text for kind, _, text in tokens(expr) if kind in ("word", "other"))
    seen: dict[str, str] = {}
    for name in _VAR.findall(code):
        if name.lower() in RESERVED and name.lower() not in seen:
            seen[name.lower()] = name
    return list(seen.values())
