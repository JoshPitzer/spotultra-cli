class SparkStore(SparkPaths):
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

    def reply_size(self, path, limit):
        parent, name = path.rsplit("/", 1)
        size = next((f.size for f in self.fs.ls(parent) if f.name == name and not f.isDir), None)
        if size is None or size > limit:
            raise ValueError(message("protocol_reply_bound"))
        return size

    def protocol_bytes(self, rel, limit):
        path = self.resolve(rel)
        size = self.reply_size(path, limit)
        frame = self.spark.read.format("binaryFile").load(path)
        rows = frame.where(frame.length <= limit).select("length", "content").take(2)
        if len(rows) != 1 or rows[0]["length"] != size or len(rows[0]["content"]) != size:
            raise ValueError(message("protocol_reply_bound"))
        return bytes(rows[0]["content"])

    def protocol_reply(self, rel, limit):
        path = self.resolve(rel)
        size = self.reply_size(path, limit)
        text = self.fs.head(path, size) if size else ""
        if len(text.encode()) != size:
            raise ValueError(message("protocol_reply_bound"))
        return text

    def read_text(self, rel):
        path = self.resolve(rel)
        return self.fs.head(path, spark_rules()["head_bytes"]) if self.fs.exists(path) else None

    def folders(self, rel):
        path, separator = self.resolve(rel), settings()["layout"]["separator"]
        return [f.name.rstrip(separator) for f in self.fs.ls(path) if f.isDir] if self.fs.exists(path) else []

    def remove(self, rel):
        self.fs.rm(self.resolve(rel), True)

    def list_files(self, rel):
        path = self.resolve(rel)
        if not self.fs.exists(path):
            return []
        return [f.name for f in self.fs.ls(path) if not f.isDir]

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
        self.fs.put(self.resolve(rel), text, True)
