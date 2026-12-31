import sys

from .errors import SpotUltraError


def main() -> None:
    try:
        from .cli import app
    except SpotUltraError as error:
        print(error, file=sys.stderr)
        sys.exit(1)
    app.main()


if __name__ == "__main__":
    main()
