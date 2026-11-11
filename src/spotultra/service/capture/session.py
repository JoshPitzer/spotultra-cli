from ...errors import ServiceError
from . import document

READY, RENDERED, FAILED = "ready", "rendered", "error "


class Session:
    def __init__(self, token: str, embed_url: str, report: str, page_name: str, settle: float, engine):
        self.call: str | None = document.start(token, embed_url, report, page_name)
        self.host = document.embed_host(embed_url)
        self.settle, self.engine = settle, engine
        self.loads = 0
        self.rendered = self.done = False
        self.blocked: list[str] = []
        self.errors: list[str] = []
        self.failure: str | None = None
        self.pixels: list[int] | None = None

    def message(self, text: str) -> None:
        if text == READY and self.call:
            call, self.call = self.call, None
            self.engine.run(call)
        elif text == RENDERED and not self.rendered:
            self.rendered = True
            self.engine.later(self.settle, self.snapshot)
        elif text.startswith(FAILED):
            self.errors.append(text[len(FAILED) :][:300])

    def navigation(self, scheme: str, host: str, main: bool | None) -> bool:
        if main:
            self.loads += 1
            if self.loads == 1:
                return True
        elif main is False and document.frame_allowed(scheme, host, self.host):
            return True
        self.blocked.append(f"{scheme}://{host}" if host else f"{scheme}:")
        return False

    def snapshot(self) -> None:
        if not self.done:
            self.engine.snapshot(self.captured)

    def captured(self, pixels: list[int] | None, failure: str | None) -> None:
        self.pixels = pixels
        self.finish(failure)

    def expire(self) -> None:
        detail = f": {'; '.join(self.errors)}" if self.errors else ""
        self.finish(f"the deployed page did not finish rendering in time{detail}")

    def finish(self, failure: str | None) -> None:
        if not self.done:
            self.done, self.failure = True, failure
            self.engine.stop()

    def outcome(self, out, seconds: float) -> dict:
        if self.failure or not self.pixels:
            raise ServiceError(self.failure or "the deployed page was not captured")
        return {"file": str(out), "pixels": self.pixels, "seconds": round(seconds, 1), "blocked": self.blocked, "errors": self.errors}
