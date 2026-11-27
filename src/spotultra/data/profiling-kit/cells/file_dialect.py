def file_rules():
    return kit_data("file_route")


def file_dialect(engine):
    return file_rules()["dialects"][engine.dialect]


def file_quote(engine, name):
    return quote(name, file_dialect(engine)["quote"])


def file_type_class(data_type):
    return type_class(data_type, file_rules()["type_classes"])
