from ... import config, datafiles

TYPES = (str, dict, list, bool)


def rules() -> dict:
    return config.data(*datafiles.CATALOG_PROFILING)


def keys() -> dict:
    return rules()["keys"]


def manifest_keys() -> dict:
    return config.data(*datafiles.EXCHANGE_LAYOUT)["profiling_manifest"]


def result_keys() -> dict:
    return config.data(*datafiles.EXCHANGE_LAYOUT)["profiling_result"]


def kit_kinds() -> dict:
    return config.data(*datafiles.PROFILING_KIT_STORE)["kinds"]


def messages() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_PROFILING)


def python_type(kind: str) -> type:
    return {t.__name__: t for t in TYPES}[rules()["types"][kind]]


def problem(file, path: str, text: str) -> str:
    return messages()["problem"].format(file=file, path=path, problem=text)


def file_problem(file, text: str) -> str:
    return messages()["file_problem"].format(file=file, problem=text)


def listed(items) -> str:
    return config.listed(items) or messages()["none"]
