try:
    import notebookutils as kit_nbu
except ImportError:
    from notebookutils import mssparkutils as kit_nbu


def spark_rules():
    return kit_data("spark")


class SparkEngine:
    def __init__(self, spark_session, workspace_id, lakehouse_id):
        self.dialect = spark_rules()["dialect"]
        self.spark = spark_session
        self.root = fill(settings()["layout"]["onelake_root"], {"workspace_id": workspace_id, "lakehouse_id": lakehouse_id})
        self.cached, self.listings = [], {}

    def resolve(self, path):
        separator = settings()["layout"]["separator"]
        return path if spark_rules()["absolute_marker"] in path else self.root + separator + path.lstrip(separator)

    def hadoop(self, path):
        p = self.spark._jvm.org.apache.hadoop.fs.Path(path)
        return p, p.getFileSystem(self.spark._jsc.hadoopConfiguration())

    def list_data_files(self, path):
        rules = spark_rules()
        p, fs = self.hadoop(path)
        it = fs.listFiles(p, True)
        out = []
        while it.hasNext():
            st = it.next()
            full = st.getPath().toString()
            rel = full[len(path) :] if full.startswith(path) else st.getPath().getName()
            if any(part.startswith(tuple(rules["hidden_prefixes"])) for part in rel.split(settings()["layout"]["separator"]) if part):
                continue
            out.append((full, st.getLen()))
            if len(out) > rules["max_listed_files"]:
                return None
        return out

    def datasets(self, path, rules):
        separator, dot = settings()["layout"]["separator"], settings()["extension_separator"]
        root = self.resolve(path).rstrip(separator)
        hidden = tuple(spark_rules()["hidden_prefixes"])
        listed = kit_nbu.fs.ls(root)

        def plain(name):
            return name.rstrip(separator)

        def reader(name):
            return rules["formats"].get(name.rsplit(dot, 1)[-1].lower()) if dot in name else None

        if rules["delta_marker"] in [plain(f.name) for f in listed]:
            return [(root.rsplit(separator, 1)[-1], root, rules["delta_format"])]
        found = []
        for f in listed:
            name = plain(f.name)
            if name.startswith(hidden):
                continue
            if f.isDir:
                inside = kit_nbu.fs.ls(f.path)
                if rules["delta_marker"] in [plain(c.name) for c in inside]:
                    found.append((name, f.path, rules["delta_format"]))
                    continue
                kinds = [k for k in (reader(c.name) for c in inside if not c.isDir) if k]
                if kinds:
                    found.append((name, f.path, max(set(kinds), key=kinds.count)))
            elif reader(name):
                found.append((name, f.path, reader(name)))
        return found

    def size(self, s):
        rules = spark_rules()
        fmt, path = s["format"].lower(), self.resolve(s["path"])
        if fmt in rules["delta_formats"]:
            d = self.spark.sql(fill(rules["describe_detail"], {"path": path})).collect()[0].asDict()
            return {"bytes": d.get(rules["detail_bytes"]), "files": d.get(rules["detail_files"]), "method": rules["size_methods"]["delta"]}
        files = self.list_data_files(path)
        if files is None:
            return {"bytes": None, "files": None, "method": message("listing_over", n=rules["max_listed_files"])}
        self.listings[s["name"]] = [f for f, _ in files]
        return {"bytes": sum(n for _, n in files), "files": len(files), "method": rules["size_methods"]["listing"]}

    def reader(self, fmt, options):
        rules = spark_rules()
        if fmt not in rules["readers"]:
            raise ValueError(message("format_unsupported", format=fmt))
        merged = dict(rules["reader_defaults"].get(fmt, {}))
        merged.update(options)
        return self.spark.read.options(**merged).format(rules["readers"][fmt])

    def register(self, s, opts, plan):
        rules, frules = spark_rules(), file_rules()
        fmt, path, o = s["format"].lower(), self.resolve(s["path"]), s.get("read_options") or {}
        is_delta = fmt in rules["delta_formats"]
        full = self.reader(fmt, o).load(path)
        notes, sampled, subset, all_files = [], False, None, None
        if plan.get("file_fraction"):
            all_files = full.inputFiles() if is_delta else self.listings.get(s["name"]) or full.inputFiles()
            subset = pick_files(sorted(all_files), plan["file_fraction"])
            df = self.spark.read.parquet(*subset) if is_delta else self.reader(fmt, o).load(subset)
            sampled = True
            notes.append(message("files_read", k=len(subset), n=len(all_files)))
        else:
            df = full
        if s.get("where"):
            df, full = df.where(s["where"]), full.where(s["where"])
        if s.get("columns"):
            df = df.select(*s["columns"])
        rows_total, estimated = None, False
        count_total = s.get("count_total", fmt in frules["count_total_formats"] and plan["strategy"] == settings()["strategies"]["full"])
        if count_total and not subset:
            rows_total = full.count()
        if plan.get("row_fraction"):
            df = df.sample(fraction=float(plan["row_fraction"]), seed=int(s.get("seed", frules["default_seed"])))
            sampled = True
            notes.append(message("row_fraction", fraction=float(plan["row_fraction"])))
        cap, capped_at = plan.get("max_rows"), None
        if cap and not (rows_total is not None and not sampled and rows_total <= cap):
            df = df.limit(int(cap))
            capped_at = int(cap)
        view = rules["view_prefix"] + s["name"]
        df = df.persist()
        self.cached.append(df)
        df.createOrReplaceTempView(view)
        if subset and fmt in frules["count_total_formats"] and not plan.get("row_fraction"):
            n_sub = df.count()
            if not capped_at or n_sub < capped_at:
                rows_total, estimated = self.estimate_rows(n_sub, subset, all_files, plan), True
        keys_view, keys_full = None, not sampled
        if plan["strategy"] == settings()["strategies"]["full"] and (sampled or capped_at):
            keys_view, keys_full = rules["keys_view_prefix"] + s["name"], True
            full.createOrReplaceTempView(keys_view)
        return {
            "view": view,
            "keys_view": keys_view,
            "keys_full": keys_full,
            "rows_total": rows_total,
            "rows_total_estimated": estimated,
            "sampled": sampled,
            "capped_at": capped_at,
            "note": join_notes(*notes),
        }

    def estimate_rows(self, n_sub, subset, all_files, plan):
        try:
            sub_bytes = 0
            for f in subset:
                p, fs = self.hadoop(f)
                sub_bytes += fs.getFileStatus(p).getLen()
            if sub_bytes and plan.get("size_bytes"):
                return int(n_sub * plan["size_bytes"] / sub_bytes)
        except Exception:
            pass
        return int(n_sub * len(all_files) / len(subset))

    def memory_bytes(self):
        rule = spark_rules()["memory"]
        per = parse_memory(self.spark.conf.get(rule["executor_memory_key"], None))
        count = next((n for n in (as_int(self.spark.conf.get(k, None)) for k in rule["executor_count_keys"]) if n), None)
        return per * (count or 1) if per else None

    def columns(self, view):
        return [(f.name, f.dataType.simpleString()) for f in self.spark.table(view).schema.fields]

    def query(self, sql):
        return [r.asDict() for r in self.spark.sql(sql).collect()]

    def write_rows(self, rel, schema, rows):
        from delta.tables import DeltaTable
        from pyspark.sql import types as spark_types

        rules = spark_rules()
        path = self.resolve(rel)
        struct = spark_types.StructType([spark_types.StructField(c, getattr(spark_types, rules["types"][t])(), True) for c, t in schema])
        data = [tuple(r.get(c) for c, _ in schema) for r in rows]
        writer = self.spark.createDataFrame(data, struct).coalesce(1).write.format(rules["write_format"]).mode(rules["write_mode"])
        for k, v in rules["write_options"].items():
            writer = writer.option(k, v)
        writer.save(path)
        return DeltaTable.forPath(self.spark, path).history(1).collect()[0][rules["version_column"]]

    def read_rows(self, rel, version, order):
        from pyspark.sql import functions as spark_functions

        rules = spark_rules()
        df = self.spark.read.format(rules["write_format"]).option(rules["version_option"], version).load(self.resolve(rel))
        return [r.asDict() for r in df.orderBy(*[spark_functions.col(c).asc() if up else spark_functions.col(c).desc() for c, up in order]).collect()]

    def read_text(self, rel):
        path = self.resolve(rel)
        return kit_nbu.fs.head(path, spark_rules()["head_bytes"]) if kit_nbu.fs.exists(path) else None

    def folders(self, rel):
        path, separator = self.resolve(rel), settings()["layout"]["separator"]
        return [f.name.rstrip(separator) for f in kit_nbu.fs.ls(path) if f.isDir] if kit_nbu.fs.exists(path) else []

    def remove(self, rel):
        kit_nbu.fs.rm(self.resolve(rel), True)

    def list_files(self, rel):
        path = self.resolve(rel)
        if not kit_nbu.fs.exists(path):
            return []
        return [f.name for f in kit_nbu.fs.ls(path) if not f.isDir]

    def read_rows_many(self, rels):
        from pyspark.sql import functions as spark_functions

        column, separator = spark_rules()["answer_file_column"], settings()["layout"]["separator"]
        by_name = {rel.rsplit(separator, 1)[-1]: rel for rel in rels}
        out = {rel: [] for rel in rels}
        if not rels:
            return out
        try:
            df = self.spark.read.parquet(*[self.resolve(r) for r in rels]).withColumn(column, spark_functions.input_file_name())
            for row in df.collect():
                d = row.asDict(recursive=True)
                name = str(d.pop(column)).rsplit(separator, 1)[-1]
                if name in by_name:
                    out[by_name[name]].append(d)
            return out
        except Exception:
            return {rel: [r.asDict(recursive=True) for r in self.spark.read.parquet(self.resolve(rel)).collect()] for rel in rels}

    def put_file(self, rel, text):
        kit_nbu.fs.put(self.resolve(rel), text, True)

    def close(self):
        for df in self.cached:
            df.unpersist()


def load_request():
    try:
        return json.loads(kit_nbu.fs.head(request_file, spark_rules()["head_bytes"]))
    except Exception:
        return {}


def spark_main():
    req = load_request()
    lakehouse = req.get("lakehouse") or {}
    if not lakehouse.get("lakehouse_id"):
        return json.dumps({"status": settings()["statuses"]["failed"], "error": message("no_request")})
    workspace = lakehouse.get("workspace_id") or kit_nbu.runtime.context[spark_rules()["workspace_context_key"]]
    engine = SparkEngine(spark, workspace, lakehouse["lakehouse_id"])
    try:
        return run_request(engine, req, pipeline_round)
    except Exception:
        import traceback

        if req.get("run_id"):
            engine.put_file(run_file(req["run_id"], "error"), traceback.format_exc())
        raise
    finally:
        engine.close()


kit_nbu.notebook.exit(spark_main())
