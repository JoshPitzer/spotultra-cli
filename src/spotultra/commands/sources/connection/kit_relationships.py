from ....core import library
from ....core.discovery import joins
from ....core.kit import names as kit_names
from ....core.kit import result as kit_result
from ....exchange import layout


def _summary(measured: dict, planned: bool = False) -> dict:
    return kit_result.profile(measured, library.spec_keys()["discovery"]["columns"]["name"], planned)


def candidates(measured: dict) -> list[tuple]:
    return joins.candidates(_summary(measured)[layout.names()["profile_record"]["tables"]])


def related(profiled: dict) -> dict:
    summary = _summary(profiled)
    pairs = joins.candidates(summary[layout.names()["profile_record"]["tables"]])
    return joins.measured(summary, kit_result.joins(profiled), pairs, kit_names.messages()["profile"])


def planned_pairs(planned: dict, cap: int) -> tuple[list[tuple], int]:
    return joins.planned_pairs(_summary(planned, planned=True), kit_result.declared_joins(planned), kit_result.declared_keys(planned), cap)


def source_related(profiled: dict, left: int, cap: int) -> dict:
    return joins.source_related(
        _summary(profiled),
        kit_result.declared_joins(profiled),
        kit_result.joins(profiled),
        kit_result.enforced(profiled),
        kit_result.unchecked(profiled),
        left,
        cap,
        kit_names.messages()["profile"],
    )
