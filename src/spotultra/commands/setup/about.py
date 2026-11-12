from ... import config


def run() -> str:
    return (config.data_root() / "scaffold" / "catalog.md").read_text()


def register(command) -> None:
    command("about", project=False)


def invoke(args):
    return run()
