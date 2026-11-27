from .... import config, datafiles


def texts() -> dict:
    return config.data(*datafiles.MESSAGES_DEVELOP)["evidence"]
