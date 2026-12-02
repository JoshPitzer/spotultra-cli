import ast
import io
from pathlib import Path

import pytest
import yaml
from catalog_test_support import install_data_folder
from kit_test_support import _source_cells

from spotultra import config, textfiles, yamltext
from spotultra.commands.setup.catalog import command as catalog_cmd
from spotultra.core import settings, specyaml
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import records as catalog_records
from spotultra.exchange import layout

SOURCE = Path(__file__).resolve().parents[1] / "src"
PACKAGE = SOURCE / "spotultra"
GOVERNED = (PACKAGE, SOURCE / "spotultra_source_adapters")
HELPER = PACKAGE / "textfiles.py"
TEXT_METHODS = {"read_text", "write_text"}
NON_FILE_OPENERS = {"Image", "made", "os", "self.opener"}
SHIPPED_TEXT = {".md", ".yaml", ".json", ".py"}
WINDOWS_ENCODING = "cp1252"
UTF8 = "utf-8"
BOM = "﻿"
SAMPLE = "parent–child N E W ١ 界"


def _fresh() -> None:
    config.data.cache_clear()
    config.clear()


@pytest.fixture
def windows_encoding(monkeypatch):
    real = io.text_encoding
    monkeypatch.setattr(io, "text_encoding", lambda encoding, stacklevel=2: WINDOWS_ENCODING if encoding is None else real(encoding, stacklevel))
    _fresh()
    yield
    _fresh()


def _governed_files():
    for root in GOVERNED:
        for path in sorted(root.rglob("*.py")):
            if PACKAGE / "data" not in path.parents and path != HELPER:
                yield path


def _text_io(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    if isinstance(node.func, ast.Name):
        return node.func.id == "open"
    if not isinstance(node.func, ast.Attribute):
        return False
    return node.func.attr in TEXT_METHODS or (node.func.attr == "open" and ast.unparse(node.func.value) not in NON_FILE_OPENERS)


@pytest.mark.parametrize(
    ("code", "flagged"),
    [
        ("path.read_text()", True),
        ("path.write_text(text, encoding='utf-8')", True),
        ("open(path)", True),
        ("io.open(path)", True),
        ("codecs.open(path)", True),
        ("path.open('a')", True),
        ("Image.open(path)", False),
        ("textfiles.read(path)", False),
    ],
)
def test_the_guard_recognises_text_file_calls(code, flagged):
    assert _text_io(ast.parse(code).body[0].value) is flagged


def test_only_textfiles_reads_or_writes_text_files():
    found = [
        f"{path.relative_to(SOURCE)}:{node.lineno}: {ast.unparse(node.func)}"
        for path in _governed_files()
        for node in ast.walk(ast.parse(textfiles.read(path)))
        if _text_io(node)
    ]
    assert not found, found


def test_the_simulation_reproduces_the_windows_default(tmp_path, windows_encoding):
    path = tmp_path / "sample.txt"
    path.write_bytes(SAMPLE.encode(UTF8))
    assert path.read_text() != SAMPLE
    with pytest.raises(UnicodeEncodeError):
        path.write_text(SAMPLE)


def test_write_stores_utf8_with_lf_line_endings_and_no_byte_order_mark(tmp_path, windows_encoding):
    path = tmp_path / "out.txt"
    textfiles.write(path, f"{SAMPLE}\n{SAMPLE}\n")
    assert path.read_bytes() == f"{SAMPLE}\n{SAMPLE}\n".encode(UTF8)


def test_read_decodes_utf8_and_drops_only_a_leading_byte_order_mark(tmp_path, windows_encoding):
    path = tmp_path / "in.txt"
    path.write_bytes(f"{BOM}{SAMPLE}\r\n{BOM}".encode(UTF8))
    assert textfiles.read(path) == f"{SAMPLE}\n{BOM}"


def test_append_adds_utf8_lines(tmp_path, windows_encoding):
    path = tmp_path / "log.jsonl"
    textfiles.append(path, SAMPLE + "\n")
    textfiles.append(path, SAMPLE + "\n")
    assert path.read_bytes() == (SAMPLE + "\n").encode(UTF8) * 2


def test_copy_keeps_the_bytes(tmp_path):
    source, target = tmp_path / "source.yaml", tmp_path / "target.yaml"
    source.write_bytes(f"{BOM}{SAMPLE}\r\n".encode(UTF8))
    textfiles.copy(source, target)
    assert target.read_bytes() == source.read_bytes()


def test_console_streams_become_utf8_and_keep_their_error_handling():
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding=WINDOWS_ENCODING, errors="backslashreplace")
    textfiles.console(stream, object())
    stream.write(SAMPLE)
    stream.flush()
    assert raw.getvalue() == SAMPLE.encode(UTF8) and stream.errors == "backslashreplace"


def test_shipped_text_reads_the_same_under_a_windows_default(windows_encoding):
    root = config.data_root()
    shipped = [p for p in sorted(root.rglob("*")) if p.suffix in SHIPPED_TEXT and not p.read_bytes().isascii()]
    assert shipped
    for path in shipped:
        assert textfiles.read(path) == path.read_bytes().decode(UTF8), path
    for path in (p for p in shipped if p.suffix == ".yaml"):
        assert config.data(*path.relative_to(root).parts) == yaml.safe_load(path.read_bytes()), path


def test_catalog_init_settles_and_copies_shipped_templates_byte_for_byte(tmp_path, monkeypatch, windows_encoding):
    install_data_folder(tmp_path, monkeypatch)
    root = Path(catalog_cmd.init()["catalog"])
    again, names = catalog_cmd.init(), layout.names()["catalog_report"]
    assert again[names["added"]] == [] and again[names["refreshed"]] == []
    template = catalog_records.report_template_dir(root)
    shipped = catalog_packaged.settings_source() / catalog_layout.REPORT_TEMPLATES_DIR / catalog_layout.DEFAULT_TEMPLATE
    for kind in catalog_layout.TEMPLATE_FILES:
        if kind != catalog_layout.VISUALS_KIND:
            assert (template / f"{kind}.yaml").read_bytes() == (shipped / f"{kind}.yaml").read_bytes()


def test_a_template_value_outside_the_windows_code_page_is_saved(catalog_root, windows_encoding):
    template = catalog_records.report_template_dir(catalog_root)
    values = {catalog_layout.THEME_KIND: {"brand": {"company": SAMPLE}}}
    settings.write_values(template, values, catalog_content.read_report_template(template), template)
    assert yamltext.read(template / f"{catalog_layout.THEME_KIND}.yaml")["brand"]["company"] == SAMPLE


def test_a_model_file_with_non_latin_text_is_read_as_written(tmp_path, windows_encoding):
    path = tmp_path / "model.yaml"
    path.write_bytes(f"labels:\n  {SAMPLE}: 界\n".encode(UTF8))
    assert specyaml.load(path) == {"labels": {SAMPLE: "界"}}


def test_the_profiling_kit_keeps_its_byte_order_mark_handling(windows_encoding):
    assert _source_cells()["count_answer"](BOM + "23") == 23
