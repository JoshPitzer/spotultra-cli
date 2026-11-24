from ....exchange import instructions, layout


def exchange_texts() -> dict:
    return layout.texts()


def exchange_names() -> dict:
    return layout.names()


def option(role: str) -> str:
    return instructions.option(role)


def dest(role: str) -> str:
    return instructions.dest(role)
