class SpotUltraError(Exception):
    pass


class ProjectError(SpotUltraError):
    pass


class SpecError(SpotUltraError):
    pass


class AuthError(SpotUltraError):
    pass


class ServiceError(SpotUltraError):
    pass


class ConfigError(SpotUltraError):
    pass


class NotConfigured(ConfigError):
    pass


class Pause(BaseException):
    def __init__(self, key: str, content: dict, text: str):
        super().__init__(text)
        self.key, self.content, self.text = key, content, text


class NeedsUser(Pause):
    pass


class Uncertain(BaseException):
    pass


class Restart(BaseException):
    pass
