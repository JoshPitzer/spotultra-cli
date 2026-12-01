from dataclasses import dataclass, field


@dataclass
class Context:
    ids: dict[str, str] = field(default_factory=dict)
    openers: dict[str, str] = field(default_factory=dict)
    bookmarks: list[dict] = field(default_factory=list)
    shown: set[str] = field(default_factory=set)
    outline: bool = False
    control_bookmarks: list[tuple[str, str]] = field(default_factory=list)
    slot_visuals: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    navigation_check: str = ""
