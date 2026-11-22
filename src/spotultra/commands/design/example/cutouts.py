from itertools import combinations, pairwise

from .... import config
from ....core.design import constants
from . import staging

EXAMPLE_DIR = "example"
RECORDS_FILE = "records.yaml"
DESIGN_FILE = "design.yaml"


def _records() -> dict:
    return config.data(EXAMPLE_DIR, RECORDS_FILE)


def _role_overlap() -> dict:
    return config.data(EXAMPLE_DIR, DESIGN_FILE)["role_overlap"]


def overlaps(box, other) -> bool:
    return max(box[0], other[0]) < min(box[2], other[2]) and max(box[1], other[1]) < min(box[3], other[3])


def within(box, region) -> bool:
    return region[0] <= box[0] and region[1] <= box[1] and box[2] <= region[2] and box[3] <= region[3]


def intersection(first, second):
    return (max(first[0], second[0]), max(first[1], second[1]), min(first[2], second[2]), min(first[3], second[3])) if overlaps(first, second) else None


def rectangle_area(box) -> int:
    return (box[2] - box[0]) * (box[3] - box[1])


def subtract(box, other) -> list[tuple[int, int, int, int]]:
    if not overlaps(box, other):
        return [tuple(box)]
    left, top, right, bottom = box
    x0, y0, x1, y1 = max(left, other[0]), max(top, other[1]), min(right, other[2]), min(bottom, other[3])
    return [
        piece
        for piece in ((left, top, x0, bottom), (x1, top, right, bottom), (x0, top, x1, y0), (x0, y1, x1, bottom))
        if piece[0] < piece[2] and piece[1] < piece[3]
    ]


def uncovered(regions: list, areas: list[tuple[list, list]]) -> list[list[int]]:
    uncovered = []
    for region in regions:
        new = [tuple(region)]
        for existing in uncovered:
            new = [piece for candidate in new for piece in subtract(candidate, existing)]
        uncovered.extend(new)
    for chosen, excludes in areas:
        visible = [tuple(region) for region in chosen]
        for exclusion in excludes:
            visible = [piece for region in visible for piece in subtract(region, exclusion)]
        for region in visible:
            uncovered = [piece for candidate in uncovered for piece in subtract(candidate, region)]
    return [list(region) for region in sorted(uncovered)]


def covered(box: list[int], areas: list[tuple[list, list]]) -> bool:
    left, top, right, bottom = box
    xs, ys = {left, right}, {top, bottom}
    for regions, excludes in areas:
        for x0, y0, x1, y1 in [*regions, *excludes]:
            xs.update(x for x in (x0, x1) if left < x < right)
            ys.update(y for y in (y0, y1) if top < y < bottom)
    return all(
        any(
            any(x0 <= x < x1 and y0 <= y < y1 for x0, y0, x1, y1 in regions) and not any(x0 <= x < x1 and y0 <= y < y1 for x0, y0, x1, y1 in excludes)
            for regions, excludes in areas
        )
        for x, _ in pairwise(sorted(xs))
        for y, _ in pairwise(sorted(ys))
    )


def visible_excludes(entry: dict) -> list:
    return [box for key in (_records()["target"]["excludes"], *staging.CHILD_EXCLUDES.values()) for box in entry.get(key, [])]


def derived_excludes(record: dict, specs: dict) -> list[str]:
    records = _records()
    targets, keys = records["stage"]["targets"], records["target"]
    changed = []
    settled = set()

    def derive(target: str) -> None:
        if target in settled:
            return
        spec = specs[target]
        for child in spec.get("cutouts", []):
            derive(child)
        entry = record[targets][target]
        previous = visible_excludes(entry)
        for key in staging.CHILD_EXCLUDES.values():
            entry.pop(key, None)
        for child in spec.get("cutouts", []):
            child_entry = record[targets][child]
            if entry[keys["status"]] == staging.CAPTURED and child_entry[keys["status"]] == staging.CAPTURED:
                visible = uncovered(child_entry[keys["regions"]], [(visible_excludes(child_entry), [])])
                regions = [shared for region in visible for body in entry[keys["regions"]] if (shared := intersection(region, body)) is not None]
                if regions:
                    entry[staging.CHILD_EXCLUDES[specs[child]["layer"]]] = [list(region) for region in sorted(set(regions))]
        current = visible_excludes(entry)
        if any(not covered(box, [(current, [])]) for box in previous) or any(not covered(box, [(previous, [])]) for box in current):
            changed.append(target)
        settled.add(target)

    for target, spec in specs.items():
        if spec["step"] == records["actions"]["layers"]:
            derive(target)
    return changed


def role_overlaps(captures: dict, bounds=None) -> list[dict]:
    records, limits = _records(), _role_overlap()
    keys, warning = records["target"], records["warning"]
    visible = {}
    for role, entry in captures.items():
        if role not in constants.LAYERS or entry[keys["status"]] != staging.CAPTURED:
            continue
        regions = []
        for region in entry.get(keys["regions"], []):
            original = intersection(region, bounds) if bounds is not None else tuple(region)
            if original is None:
                continue
            pieces = uncovered([original], [(visible_excludes(entry), [])])
            area = sum(rectangle_area(piece) for piece in pieces)
            if area:
                regions.append((original, pieces, area))
        visible[role] = regions
    out = []
    for (first, left), (second, right) in combinations(visible.items(), 2):
        conflicts = []
        for (one, one_pieces, one_area), (two, two_pieces, two_area) in ((one, two) for one in left for two in right):
            shared = [overlap for a in one_pieces for b in two_pieces if (overlap := intersection(a, b)) is not None]
            if sum(rectangle_area(piece) for piece in shared) < limits["share"] * min(one_area, two_area):
                continue
            dx = max(limits["min_inset"], limits["inset"] * min(one[2] - one[0], two[2] - two[0]))
            dy = max(limits["min_inset"], limits["inset"] * min(one[3] - one[1], two[3] - two[1]))
            core = intersection((one[0] + dx, one[1] + dy, one[2] - dx, one[3] - dy), (two[0] + dx, two[1] + dy, two[2] - dx, two[3] - dy))
            if core is not None and any(overlaps(piece, core) for piece in shared):
                conflicts.extend(shared)
        if conflicts:
            regions = uncovered(conflicts, [])
            out.append(
                {warning["roles"]: [first, second], warning["regions"]: regions, warning["overlap_pixels"]: sum(rectangle_area(region) for region in regions)}
            )
    return out
