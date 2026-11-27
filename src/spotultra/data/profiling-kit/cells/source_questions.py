class SqlQuestions:
    def __init__(self, src, budget, opts=None):
        self.src, self.budget = src, budget
        self.values = dict(budget, **(opts or {}))

    def check_row_unit(self, strategy):
        patterns = settings()["row_unit_reads"]
        template = self.src["reads"].get(strategy) or ""
        if not re.fullmatch(patterns["reads." + strategy], template.strip()):
            raise ValueError(message("unknown_read_unit", field=strategy))
        clause = self.src.get("sampling_clause") or ""
        if strategy == "sample" and not re.fullmatch(patterns["sampling_clause"], clause.strip()):
            raise ValueError(message("unknown_read_unit", field="sampling_clause"))

    def can_sample(self, o):
        return bool(self.src.get("sampling_clause") and self.src["reads"].get("sample")) and self.read(o, "sample").split() != self.read(o, "whole").split()

    def can_cap(self, o):
        return bool(self.src["reads"].get("capped")) and self.read(o, "capped").split() != self.read(o, "whole").split()

    def can_measure(self, model, o):
        return bool(self.src.get("measure_query"))

    def can_check(self):
        return bool(self.src.get("orphan_query"))

    def can_dedupe(self):
        return bool(self.src.get("duplicate_query"))

    def can_top(self):
        return bool(self.src.get("top_values_table_query"))

    def ident(self, name):
        return quote(str(name), self.src["identifier"])

    def lit(self, text):
        return quote(str(text), self.src["literal"])

    def table(self, o):
        ref = self.src["table_ref"]
        return fill(ref["with_schema"] if o["schema"] else ref["without_schema"], {"schema": self.ident(o["schema"]), "table": self.ident(o["name"])})

    def finish(self, sql, answer=None):
        return {"query": sql + fill(self.src["query_suffix"], self.budget), "answer": answer or self.src["answer"]}

    def read(self, o, strategy):
        size = row_limit(self.budget, o, strategy)
        if strategy in ("sample", "capped"):
            self.check_row_unit(strategy)
        clause = fill(self.src.get("sampling_clause") or "", {"rows": size, "seed": self.budget["sample_seed"]})
        return fill(self.src["reads"][strategy], {"table": self.table(o), "sampling_clause": clause, "rows": size})

    def read_query(self, template, o, strategy, fields):
        expression = self.read(o, strategy)
        query = fill(template, dict(fields, read=expression))
        if strategy in ("sample", "capped"):
            whole = fill(template, dict(fields, read=self.read(o, "whole")))
            if query.split() == whole.split() or expression not in query:
                raise ValueError(message("unused_bounded_read", table=o["key"]))
        return self.finish(query)

    def metadata(self):
        return [
            dict(self.finish(fill(q["query"], self.values), q.get("answer")), kind=kind)
            for kind, q in self.src["metadata"].items()
            if kind in kit_data("answers")["model_order"]
        ]

    def text(self, expr, kind, col=None):
        if kind == "value" and col is not None:
            kind = self.src["to_text_by_type"].get(str(col["data_type"]).lower()) or self.src["to_text_by_class"].get(col["type_class"]) or kind
        return fill(self.src["to_text"][kind], {"expr": expr})

    def measure_expr(self, measure, col):
        prefix = kit_data("answers")["cast_prefix"]
        column = self.ident(col["name"]) if col else ""
        if measure.startswith(prefix):
            cast = self.src["cast"]
            return fill(cast["expr"], {"column": column, "target": cast["targets"][measure[len(prefix) :]]}), cast["text"]
        m = self.src["measures"][measure]
        return fill(m["expr"], {"column": column}), m["text"]

    def unpivot(self, entries, row_key, value_key):
        s = self.src
        selects, rows, values = [], [], []
        for i, (expr, kind, col, fields) in enumerate(entries):
            alias = fill(s["measure_alias"], {"index": i})
            value = fill(s[value_key], {"value": self.text(fill(s["value_ref"], {"alias": alias}), kind, col)})
            selects.append(fill(s["measure_aggregate"], {"expr": expr, "alias": alias}))
            rows.append(fill(s[row_key], dict(fields, value=value, position=i + 1)))
            values.append(value)
        return s["list"].join(selects), s["row_separator"].join(rows), s["list"].join(values)

    def measure_parts(self, o, strategy, asks):
        s = self.src
        parts = []
        for chunk in chunks([(None, kit_data("answers")["rows_measure"]), *asks], s.get("max_select_items")):
            entries = []
            for col, measure in chunk:
                expr, kind = self.measure_expr(measure, col)
                entries.append((expr, kind, col, {"column": self.lit(col["name"] if col else ""), "measure": self.lit(measure)}))
            aggregates, rows, values = self.unpivot(entries, "measure_row", "measure_value")
            q = self.read_query(s["measure_query"], o, strategy, {"aggregates": aggregates, "rows": rows, "values": values})
            q["expected"] = [(col["name"] if col else "", measure) for col, measure in chunk]
            parts.append(q)
        return parts

    def row_count(self, o):
        return self.finish(fill(self.src["row_count_query"], {"table": self.table(o)}))

    def top_chunks(self, cols):
        return chunks(list(cols), self.budget["max_top_columns"], self.src.get("max_select_items"))

    def top_values_parts(self, o, strategy, cols, n):
        s = self.src
        parts = []
        for chunk in self.top_chunks(cols):
            entries = [(self.ident(c["name"]), "value", c, {"column": self.lit(c["name"])}) for c in chunk]
            columns, rows, values = self.unpivot(entries, "top_values_row", "top_values_value")
            q = self.read_query(s["top_values_table_query"], o, strategy, {"columns": columns, "rows": rows, "values": values, "n": n})
            parts.append(dict(q, columns=[c["name"] for c in chunk]))
        return parts

    def refs(self, alias, cols):
        return [fill(self.src["column_ref"], {"alias": alias, "column": self.ident(c)}) for c in cols]

    def not_null(self, refs):
        return self.src["and"].join(fill(self.src["not_null"], {"ref": r}) for r in refs)

    def orphans(self, child, child_cols, parent, parent_cols):
        s = self.src
        cr, pr = self.refs(s["child_alias"], child_cols), self.refs(s["parent_alias"], parent_cols)
        match = s["and"].join(fill(s["equals"], {"left": p, "right": c}) for p, c in zip(pr, cr, strict=False))
        return self.finish(
            fill(s["orphan_query"], {"child": self.table(child), "parent": self.table(parent), "child_not_null": self.not_null(cr), "match": match})
        )

    def duplicates(self, parent, parent_cols):
        s = self.src
        pr = self.refs(s["parent_alias"], parent_cols)
        return self.finish(
            fill(s["duplicate_query"], {"parent": self.table(parent), "parent_columns": s["list"].join(pr), "parent_not_null": self.not_null(pr)})
        )


class ODataQuestions:
    def __init__(self, src, budget, opts=None):
        self.src, self.budget = src, budget

    def can_sample(self, o):
        return False

    def can_cap(self, o):
        return False

    def can_measure(self, model, o):
        agg = model["aggregation"]
        return bool(self.src.get("aggregate")) and (agg["all"] or o["name"] in agg["sets"])

    def can_check(self):
        return False

    def can_dedupe(self):
        return False

    def can_top(self):
        return False

    def ask(self, spec, values):
        return {"path": fill(spec["path"], values), "query": fill(spec["query"], values), "answer": spec["answer"]}

    def metadata(self):
        return [dict(self.ask(q, {}), kind=kind) for kind, q in self.src["metadata"].items() if kind in kit_data("answers")["model_order"]]

    def row_count(self, o):
        return self.ask(self.src["row_count"], {"entity_set": o["name"]})

    def measure_parts(self, o, strategy, asks):
        spec = self.src["aggregate"]
        items, aliases = [], {}
        for i, (col, measure) in enumerate([(None, kit_data("answers")["rows_measure"]), *asks]):
            alias = fill(spec["alias"], {"index": i})
            aliases[alias] = [col["name"] if col else "", measure]
            if col is None:
                items.append(fill(spec["rows_item"], {"alias": alias}))
            else:
                items.append(fill(spec["item"], {"column": col["name"], "method": self.src["aggregate_methods"][measure], "alias": alias}))
        q = self.ask(spec, {"entity_set": o["name"], "items": spec["separator"].join(items)})
        q["aliases"] = aliases
        q["expected"] = list(aliases.values())
        return [q]


QUESTION_STYLES = {"sql": SqlQuestions, "odata": ODataQuestions}


def questions_for(src, budget, opts=None):
    return QUESTION_STYLES[src["style"]](src, budget, opts)
