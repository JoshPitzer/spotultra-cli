from ... import config, datafiles, textfiles


def run() -> str:
    return textfiles.read(config.data_root().joinpath(*datafiles.SCAFFOLD_CATALOG))


def register(command) -> None:
    command("about", project=False)


def invoke(args):
    return run()
