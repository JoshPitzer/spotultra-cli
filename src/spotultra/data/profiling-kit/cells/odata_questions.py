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
