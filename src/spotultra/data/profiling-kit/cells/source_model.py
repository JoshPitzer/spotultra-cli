MODEL_READERS = {
    "tables": model_tables,
    "odata_metadata": model_odata,
    "columns": model_columns,
    "keys": model_keys,
    "foreign_keys": model_foreign_keys,
    "indexes": model_indexes,
    "statistics": model_statistics,
    "frequent_values": model_frequent_values,
}


def build_model(src, answers):
    m = new_model()
    for kind in kit_data("answers")["model_order"]:
        if kind in answers and answers[kind] is not None:
            MODEL_READERS[kind](m, answers[kind], src)
            m["kinds"].append(kind)
    return m
