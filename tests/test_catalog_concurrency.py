import hashlib
import json
import multiprocessing
import os
import time
from contextlib import contextmanager
from pathlib import Path

from spotultra.core.catalog import examples as catalog_examples
from spotultra.core.catalog import install as catalog_install
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import pointer as catalog_pointer


def _child_environment(auth_home):
    os.environ["SPOTULTRA_AUTH_HOME"] = auth_home
    os.environ.pop("SPOTULTRA_CATALOG", None)
    os.chdir(Path(auth_home).parent)


def _register_examples(auth_home, root, sources, barrier, result):
    _child_environment(auth_home)
    added, refused = [], []
    for source in sources:
        barrier.wait(timeout=20)
        entry = catalog_examples.add_example(Path(root), source)
        (refused if entry.get("already_stored") else added).append(entry if entry.get("already_stored") else entry["example"])
    result.send({"added": added, "refused": refused})
    result.close()


def _remember_catalogs(auth_home, roots, barrier, result):
    _child_environment(auth_home)
    for root in roots:
        barrier.wait(timeout=20)
        catalog_pointer.remember(Path(root))
    result.send(len(roots))
    result.close()


def _run_workers(context, target, jobs):
    barrier = context.Barrier(len(jobs))
    children, receivers = [], []
    try:
        for job in jobs:
            receiver, sender = context.Pipe(duplex=False)
            process = context.Process(target=target, args=(*job, barrier, sender))
            process.start()
            sender.close()
            children.append(process)
            receivers.append(receiver)
        deadline = time.monotonic() + 30
        for process in children:
            process.join(timeout=max(0, deadline - time.monotonic()))
        assert all(process.exitcode == 0 for process in children), [(process.pid, process.exitcode) for process in children]
        assert all(receiver.poll(timeout=1) for receiver in receivers)
        return [receiver.recv() for receiver in receivers]
    finally:
        for process in children:
            if process.is_alive():
                process.terminate()
            process.join(timeout=5)
        for receiver in receivers:
            receiver.close()


def _read_json(auth_home, path, key, ready, stop, result):
    _child_environment(auth_home)
    versions, reads = set(), 0
    deadline = time.monotonic() + 40
    while not stop.is_set():
        data = json.loads(Path(path).read_text())
        assert isinstance(data, dict) and isinstance(data[key], list)
        versions.add(len(data[key]))
        reads += 1
        ready.set()
        if time.monotonic() >= deadline:
            raise TimeoutError("JSON reader was not stopped")
    result.send({"reads": reads, "versions": versions})
    result.close()


@contextmanager
def _watching_json(context, auth_home, path, key):
    ready, stop = context.Event(), context.Event()
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(target=_read_json, args=(auth_home, str(path), key, ready, stop, sender))
    process.start()
    sender.close()
    try:
        assert ready.wait(timeout=20), (process.pid, process.exitcode)
        yield
        stop.set()
        process.join(timeout=10)
        assert process.exitcode == 0, (process.pid, process.exitcode)
        assert receiver.poll(timeout=1)
        observed = receiver.recv()
        assert observed["reads"] > 1 and len(observed["versions"]) > 1, observed
    finally:
        stop.set()
        if process.is_alive():
            process.terminate()
        process.join(timeout=5)
        receiver.close()


def _source_batches(tmp_path, workers, rounds):
    folder = tmp_path / "inputs"
    folder.mkdir()
    batches = []
    for worker in range(workers):
        batch = []
        for round_number in range(rounds):
            path = folder / f"{worker}-{round_number}.png"
            path.write_bytes(b"\x89PNG\r\n\x1a\n" + f"synthetic {worker} {round_number}".encode())
            batch.append(str(path))
        batches.append(batch)
    return batches


def _assert_registered_bytes(root, sources):
    expected = {hashlib.sha256(Path(source).read_bytes()).hexdigest(): Path(source).read_bytes() for source in sources}
    entries = catalog_examples.examples(root)
    assert len(entries) == len(expected)
    assert {entry["sha256"] for entry in entries} == set(expected)
    raw_paths = {catalog_examples.example_raw(root, entry) for entry in entries}
    assert set((catalog_examples.examples_home(root) / catalog_layout.EXAMPLES_RAW_DIR).glob("*.png")) == raw_paths
    for entry in entries:
        assert catalog_examples.example_raw(root, entry).read_bytes() == expected[entry["sha256"]]


def test_simultaneous_distinct_image_registrations_keep_every_entry_and_raw_file(catalog_root, tmp_path):
    context = multiprocessing.get_context("spawn")
    batches = _source_batches(tmp_path, workers=6, rounds=4)
    auth_home = os.environ["SPOTULTRA_AUTH_HOME"]
    results = _run_workers(context, _register_examples, [(auth_home, str(catalog_root), batch) for batch in batches])
    assert all(len(result["added"]) == 4 and result["refused"] == [] for result in results)
    _assert_registered_bytes(catalog_root, [source for batch in batches for source in batch])


def test_simultaneous_identical_images_have_one_success_and_refuse_every_duplicate(catalog_root, tmp_path):
    context = multiprocessing.get_context("spawn")
    batches = _source_batches(tmp_path, workers=6, rounds=1)
    original = Path(batches[0][0]).read_bytes()
    for batch in batches:
        Path(batch[0]).write_bytes(original)
    auth_home = os.environ["SPOTULTRA_AUTH_HOME"]
    results = _run_workers(context, _register_examples, [(auth_home, str(catalog_root), batch) for batch in batches])
    added = [example for result in results for example in result["added"]]
    refused = [error for result in results for error in result["refused"]]
    assert len(added) == 1 and len(refused) == len(batches) - 1
    assert all(entry["example"] == added[0] and entry.get("already_stored") for entry in refused)
    _assert_registered_bytes(catalog_root, [batches[0][0]])
    before = catalog_examples.examples(catalog_root)
    repeated = catalog_examples.add_example(catalog_root, batches[-1][0])
    assert repeated["example"] == added[0] and repeated["already_stored"]
    assert catalog_examples.examples(catalog_root) == before
    _assert_registered_bytes(catalog_root, [batches[0][0]])


def test_manifest_readers_always_see_complete_json_while_images_are_registered(catalog_root, tmp_path):
    context = multiprocessing.get_context("spawn")
    batches = _source_batches(tmp_path, workers=4, rounds=20)
    seed = tmp_path / "seed.png"
    seed.write_bytes(b"synthetic seed image")
    catalog_examples.add_example(catalog_root, seed)
    auth_home = os.environ["SPOTULTRA_AUTH_HOME"]
    manifest = catalog_examples.examples_home(catalog_root) / catalog_layout.EXAMPLES_MANIFEST
    with _watching_json(context, auth_home, manifest, "images"):
        results = _run_workers(context, _register_examples, [(auth_home, str(catalog_root), batch) for batch in batches])
    assert all(len(result["added"]) == 20 and result["refused"] == [] for result in results)
    _assert_registered_bytes(catalog_root, [str(seed), *(source for batch in batches for source in batch)])


def test_simultaneous_remember_calls_keep_every_root_and_publish_complete_json(tmp_path, monkeypatch):
    context = multiprocessing.get_context("spawn")
    auth_home = str(tmp_path / "dot")
    monkeypatch.setenv("SPOTULTRA_AUTH_HOME", auth_home)
    roots = []
    for number in range(21):
        location = tmp_path / f"home-{number}"
        location.mkdir()
        roots.append(Path(catalog_install.create(location, "tenant")["catalog"]))
    pointer = Path(auth_home) / catalog_layout.POINTER_FILE
    pointer.unlink()
    catalog_pointer.remember(roots[0])
    batches = [[str(root) for root in roots[1 + worker :: 4]] for worker in range(4)]
    with _watching_json(context, auth_home, pointer, catalog_layout.KNOWN_KEY):
        assert _run_workers(context, _remember_catalogs, [(auth_home, batch) for batch in batches]) == [5] * 4
    data = json.loads(pointer.read_text())
    remembered = [entry["catalog"] for entry in data[catalog_layout.KNOWN_KEY]]
    assert len(remembered) == len(roots) and set(remembered) == {str(root) for root in roots}
    assert data["catalog"] == remembered[0]
    present, gone = catalog_pointer.known()
    assert set(present) == set(roots) and gone == []
