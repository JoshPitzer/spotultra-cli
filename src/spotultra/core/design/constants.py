from ... import config, datafiles

TARGET_LAYER = "layer"
TARGET_FILE = "file"
TARGET_ROLES = config.data(*datafiles.EXAMPLE_RECORDS)["target_roles"]
CANVAS_TARGET = TARGET_ROLES["canvas"]
BACKGROUND_TARGET = TARGET_ROLES["background"]
CHART_AREA_TARGET = TARGET_ROLES["chart_area"]
FIGURES_TARGET = TARGET_ROLES["figures"]
NAVIGATION_TARGET = TARGET_ROLES["navigation"]


def constants_data() -> dict:
    return config.data(*datafiles.DESIGN_CONSTANTS)


def framing_data() -> dict:
    return config.data(*datafiles.DESIGN_FRAMING)


def measure_data() -> dict:
    return config.data(*datafiles.DESIGN_MEASURE)


def rendering_data() -> dict:
    return config.data(*datafiles.DESIGN_RENDERING)


def messages() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_DESIGN)


def records() -> dict:
    return config.data(*datafiles.EXAMPLE_RECORDS)


def _limit(name: str) -> int | float:
    return constants_data()["limits"][name]


def _target_file(target: str) -> str:
    return config.data(*datafiles.EXAMPLE_TARGETS)[target][TARGET_FILE]


CANVAS_FILE = _target_file(CANVAS_TARGET)
BACKGROUND_FILE = _target_file(BACKGROUND_TARGET)
LAYERS = tuple(target[TARGET_LAYER] for target in config.data(*datafiles.EXAMPLE_TARGETS).values() if TARGET_LAYER in target)
MARGIN = _limit("margin")
DIAGONAL = 1 - 2**-0.5
FRAME_TOLERANCE = _limit("frame_tolerance")
CANVAS_TOLERANCE = _limit("canvas_tolerance")
QUANTUM = _limit("quantum")
CANVAS_LEVEL = _limit("canvas_level")
RING_RATIO = _limit("ring_ratio")
CENTRE = _limit("centre")
CANVAS_MIN_SHARE = _limit("canvas_min_share")
CANVAS_EDGES = _limit("canvas_edges")
BORDER_TOLERANCE = _limit("border_tolerance")
LOOK_TARGET = _limit("look_target")
LOOK_MAX_SCALE = _limit("look_max_scale")
BLOCK_GAP_SHARE = _limit("block_gap_share")
BLOCK_LIMIT = _limit("block_limit")
BLOCK_TOLERANCE = _limit("block_tolerance")
BACKING_SAMPLES = _limit("backing_samples")
BACKING_GRID = _limit("backing_grid")
SURROUND_SHARE = _limit("surround_share")
BACKING_SHARE = _limit("backing_share")
OUTLINE_COVER = _limit("outline_cover")
STROKE_SHARE = _limit("stroke_share")
MARK_SIZE_SHARE = _limit("mark_size_share")
MARK_SHARE = _limit("mark_share")
MARK_LIMIT = _limit("mark_limit")
UNCOVERED_LIMIT = _limit("uncovered_limit")
RUN_MIN = _limit("run_min")
CONTENT_LEVEL = _limit("content_level")
CONTENT_GAP_SHARE = _limit("content_gap_share")
MIN_SPAN_SHARE = _limit("min_span_share")
CANVAS_GAP_SHARE = _limit("canvas_gap_share")
CONTENT_TOLERANCE = _limit("content_tolerance")
BAND_TOLERANCE = _limit("band_tolerance")
ACROSS_SHARE = _limit("across_share")
WHITE = _limit("white")
GRID = _limit("grid")
INK = _limit("ink")
SMALL_TEXT = _limit("small_text")
CONTROL_PAD = _limit("control_pad")
COVERED_AREA_SHARE = _limit("covered_area_share")
TRANSPARENT = (255, 255, 255, 0)
Box = tuple[int, int, int, int]
