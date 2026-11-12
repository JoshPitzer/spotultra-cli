from ...core import library


def listing() -> list[dict]:
    return [
        {"template": name, "verified": bool(t.get("verified")), "params": ", ".join(t.get("parameters") or {}), "about": t.get("description", "")}
        for name, t in library.sources().items()
    ]


def run(name: str | None = None):
    return library.source_text(name) if name else listing()


def register(command) -> None:
    c = command("sources", project=False)
    c.arg("name", nargs="?")


def invoke(args):
    return run(args.name)
