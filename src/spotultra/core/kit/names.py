from ... import config, datafiles


def route() -> dict:
    return config.data(*datafiles.PROFILING_KIT_ROUTE)


def pipeline() -> dict:
    return config.data(*datafiles.PROFILING_KIT_PIPELINE)


def kit_settings() -> dict:
    return config.data(*datafiles.PROFILING_KIT_SETTINGS)


def notebook() -> dict:
    return config.data(*datafiles.PROFILING_KIT_NOTEBOOK)


def messages() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_KIT)


def filled(value, values: dict):
    if isinstance(value, dict):
        return {key: filled(inner, values) for key, inner in value.items()}
    if isinstance(value, list):
        return [filled(inner, values) for inner in value]
    return value.format_map(values) if isinstance(value, str) else value


def listed(items) -> str:
    return config.listed(items)
