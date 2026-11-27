class SparkEngine(SparkScan, SparkStore):
    def __init__(self, spark_session, workspace_id, lakehouse_id, filesystem):
        self.fs = filesystem
        self.dialect = spark_rules()["dialect"]
        self.spark = spark_session
        self.root = fill(settings()["layout"]["onelake_root"], {"workspace_id": workspace_id, "lakehouse_id": lakehouse_id})
        self.cached, self.listings = [], {}
