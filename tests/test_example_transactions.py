import hashlib
import multiprocessing
import os
import time
import traceback
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from spotultra.commands.design.example import command as example
from spotultra.commands.design.example import layers as example_layers
from spotultra.commands.design.example import refine as example_refine
from spotultra.commands.design.example import staging as example_staging
from spotultra.commands.design.example import state as example_state
from spotultra.core.catalog import examples as catalog_examples


def _child_environment(root, auth_home):
    os.environ["SPOTULTRA_CATALOG"] = root
    os.environ["SPOTULTRA_AUTH_HOME"] = auth_home
    os.chdir(root)


def _edit(root, auth_home, identity, box, entered, release, started, result):
    _child_environment(root, auth_home)
    original = example_refine.apply

    def paused(*args, **kwargs):
        entered.set()
        if release is not None and not release.wait(timeout=15):
            raise TimeoutError("refinement was not released")
        return original(*args, **kwargs)

    example_refine.apply = paused
    try:
        if started is not None:
            started.set()
        output = example.run(identity, "layers", None, None, "figures", add=box)
        result.send({"regions": output["regions"]["canvas-figures"]})
    except BaseException:
        result.send({"error": traceback.format_exc()})
        raise
    finally:
        result.close()


def _rendering_edit(root, auth_home, identity, entered, release, result):
    _child_environment(root, auth_home)
    original = example_layers.render_files

    def paused(*args, **kwargs):
        entered.set()
        if not release.wait(timeout=15):
            raise TimeoutError("rendering was not released")
        return original(*args, **kwargs)

    example_layers.render_files = paused
    try:
        output = example.run(identity, "layers", None, None, "figures", add="40,30,55,45")
        result.send({"regions": output["regions"]["canvas-figures"]})
    except BaseException:
        result.send({"error": traceback.format_exc()})
        raise
    finally:
        result.close()


def _read(root, auth_home, identity, action, started, finished, result):
    _child_environment(root, auth_home)
    started.set()
    try:
        output = example_state.state(Path(root), identity) if action == "state" else example.run(identity, "measure", None, "0,0,96,64", None, row=10)
        result.send(output)
    except BaseException:
        result.send({"error": traceback.format_exc()})
        raise
    finally:
        finished.set()
        result.close()


def _crop(root, auth_home, identity, entered, release, result):
    _child_environment(root, auth_home)
    original = Image.Image.save

    def paused(image, destination, *args, **kwargs):
        if hasattr(destination, "write"):
            destination.write(b"\x89PNG\r\n\x1a\npartial")
        else:
            Path(destination).write_bytes(b"\x89PNG\r\n\x1a\npartial")
        entered.set()
        if not release.wait(timeout=15):
            raise TimeoutError("crop encoding was not released")
        if hasattr(destination, "seek"):
            destination.seek(0)
            destination.truncate()
        return original(image, destination, *args, **kwargs)

    Image.Image.save = paused
    try:
        output = example.run(identity, "measure", None, "4,4,36,28", None, crop=True)
        result.send({"look": output["look"]})
    except BaseException:
        result.send({"error": traceback.format_exc()})
        raise
    finally:
        result.close()


def _start(context, target, *args):
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(target=target, args=(*args, sender))
    process.start()
    sender.close()
    return process, receiver


def _finish(children):
    deadline = time.monotonic() + 25
    for process, _ in children:
        process.join(timeout=max(0, deadline - time.monotonic()))
    assert all(process.exitcode == 0 for process, _ in children), [(process.pid, process.exitcode) for process, _ in children]
    outputs = []
    for _, receiver in children:
        assert receiver.poll(timeout=1)
        output = receiver.recv()
        assert "error" not in output, output
        outputs.append(output)
    return outputs


def _cleanup(children, releases=()):
    for release in releases:
        release.set()
    for process, receiver in children:
        if process.is_alive():
            process.terminate()
        process.join(timeout=5)
        receiver.close()


def _prepared(catalog_root, tmp_path, monkeypatch, count=1):
    monkeypatch.chdir(catalog_root)
    identities = []
    for number in range(count):
        image = Image.new("RGB", (96, 64), (230 + number, 240, 250))
        draw = ImageDraw.Draw(image)
        draw.rectangle((4, 4, 35, 27), fill=(20 + number, 40, 80))
        source = tmp_path / f"report-{number}.png"
        image.save(source)
        identity = example.run(None, None, str(source), None, None)["example"]
        example.run(identity, "canvas", None, "0,0,96,64", None)
        example.run(identity, "background", None, None, None)
        example.run(identity, "layers", None, "5,5,20,20", "figures")
        identities.append(identity)
    return identities


def test_same_example_refinements_serialize_and_retain_both_updates(catalog_root, tmp_path, monkeypatch):
    identity = _prepared(catalog_root, tmp_path, monkeypatch)[0]
    context = multiprocessing.get_context("spawn")
    first_entered, second_entered, release, started = (context.Event() for _ in range(4))
    auth_home = os.environ["SPOTULTRA_AUTH_HOME"]
    children = []
    try:
        children.append(_start(context, _edit, str(catalog_root), auth_home, identity, "25,5,35,15", first_entered, release, None))
        assert first_entered.wait(timeout=10)
        children.append(_start(context, _edit, str(catalog_root), auth_home, identity, "40,5,50,15", second_entered, None, started))
        assert started.wait(timeout=10)
        assert not second_entered.wait(timeout=0.4)
        release.set()
        outputs = _finish(children)
        assert second_entered.is_set() and len(outputs) == 2
        record = example_staging.manifest(catalog_examples.example_stage(catalog_root, identity))
        assert {tuple(box) for box in record["targets"]["canvas-figures"]["regions"]} == {(5, 5, 20, 20), (25, 5, 35, 15), (40, 5, 50, 15)}
    finally:
        _cleanup(children, [release])


@pytest.mark.parametrize("action", ["state", "measure"])
def test_same_example_readers_wait_for_complete_generation(catalog_root, tmp_path, monkeypatch, action):
    identity = _prepared(catalog_root, tmp_path, monkeypatch)[0]
    context = multiprocessing.get_context("spawn")
    entered, release, started, finished = (context.Event() for _ in range(4))
    auth_home = os.environ["SPOTULTRA_AUTH_HOME"]
    children = []
    try:
        children.append(_start(context, _rendering_edit, str(catalog_root), auth_home, identity, entered, release))
        assert entered.wait(timeout=10)
        children.append(_start(context, _read, str(catalog_root), auth_home, identity, action, started, finished))
        assert started.wait(timeout=10)
        assert not finished.wait(timeout=0.4)
        release.set()
        outputs = _finish(children)
        assert finished.is_set()
        assert outputs[0]["regions"] == [[5, 5, 20, 20], [40, 30, 55, 45]]
        if action == "state":
            assert outputs[1]["targets"]["canvas-figures"] == "captured"
            assert not outputs[1].get("generation_incomplete")
        else:
            assert outputs[1]["line"]["row"] == 10
    finally:
        _cleanup(children, [release])


def test_measured_crop_replaces_a_complete_png_atomically(catalog_root, tmp_path, monkeypatch):
    identity = _prepared(catalog_root, tmp_path, monkeypatch)[0]
    crop = Path(example.run(identity, "measure", None, "4,4,36,28", None, crop=True)["look"])
    with Image.open(crop) as generated:
        expected_size = generated.size
    Image.new("RGB", expected_size, (70, 80, 90)).save(crop)
    old = crop.read_bytes()
    context = multiprocessing.get_context("spawn")
    entered, release = context.Event(), context.Event()
    children = []
    try:
        children.append(_start(context, _crop, str(catalog_root), os.environ["SPOTULTRA_AUTH_HOME"], identity, entered, release))
        assert entered.wait(timeout=10)
        assert crop.read_bytes() == old
        with Image.open(crop) as visible:
            visible.verify()
        release.set()
        output = _finish(children)[0]
        assert Path(output["look"]) == crop
        assert hashlib.sha256(crop.read_bytes()).digest() != hashlib.sha256(old).digest()
        with Image.open(crop) as visible:
            assert visible.size == expected_size and visible.convert("RGB").getpixel((10, 10)) == (20, 40, 80)
    finally:
        _cleanup(children, [release])
