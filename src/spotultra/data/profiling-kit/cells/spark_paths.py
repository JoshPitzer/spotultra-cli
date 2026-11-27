def spark_rules():
    return kit_data("spark")


class SparkPaths:
    def resolve(self, path):
        separator = settings()["layout"]["separator"]
        return path if spark_rules()["absolute_marker"] in path else self.root + separator + path.lstrip(separator)
