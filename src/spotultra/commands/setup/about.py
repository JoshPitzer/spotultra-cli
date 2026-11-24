from ... import config, datafiles


def run() -> str:
    return (config.data_root().joinpath(*datafiles.SCAFFOLD_CATALOG)).read_text()


def register(command) -> None:
    command("about", project=False)


def invoke(args):
    return run()
