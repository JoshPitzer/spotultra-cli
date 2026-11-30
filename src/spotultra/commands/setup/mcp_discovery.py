import sys
from pathlib import Path


def run() -> dict:
    descriptor = Path(__file__).resolve().parents[2] / "data" / "mcp-discovery.json"
    return {
        "schema_version": 1,
        "package": "spotultra",
        "interpreter": str(Path(sys.executable).absolute()),
        "descriptor_path": str(descriptor),
    }


def register(command) -> None:
    command("mcp-discovery", project=False, logged=False).defaults(json=True)


def invoke(args):
    return run()
