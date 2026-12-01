import itertools
from pathlib import Path

from spotultra_source_adapters.runtime import identity, registration

from ....core import library
from ....core.kit import names as kit_names
from ....core.kit import pipeline as kit_pipeline
from ....core.kit import request
from ....core.kit import result as kit_result
from ....core.profiling import protocol, resolve
from ....errors import ProjectError
from ....exchange import layout
from ...shared import catalog_context
from . import kit_items, kit_passes, kit_relationships, kit_state, messages


def setup(root: Path, entry: dict, connection_type: str, name: str) -> dict:
    keys, manifest = kit_names.route()["source"], layout.names()["profiling_manifest"]
    resolved, owns = resolve.chain(root, entry[manifest["source"]])
    if resolved["style"] == kit_names.kit_settings()["adapter_style"]:
        adapter, digest = protocol.release(resolved)
        try:
            registration(adapter, connection_type, entry, resolved["sink"])
        except ValueError as error:
            raise ProjectError(str(error)) from error
        resolved = dict(
            resolved,
            release_identity=identity(adapter, digest),
            adapter_digest=digest,
            transport=adapter.TRANSPORT,
            connector=connection_type,
            methods=adapter.METHODS,
            count={"kind": adapter.COUNT_KIND},
        )
    return {
        keys["name"]: name,
        keys["file"]: entry[manifest["source"]],
        keys["connection_type"]: connection_type,
        keys["chain"]: [path.stem for path, _ in owns],
        keys["resolved"]: resolved,
    }


def slot_values(entry: dict, path: str) -> dict:
    shape = entry.get(layout.names()["profiling_manifest"]["path"])
    return (library.path_values(shape, path) or {}) if shape else {}


class Source:
    def __init__(
        self, root: Path, work, workspace: str, items: dict, connection_id: str, source: dict, asked: tuple[dict, int, dict, bool], say, *, mappings=()
    ):
        self.root, self.work, self.workspace, self.items, self.connection_id, self.source = root, work, workspace, items, connection_id, source
        self.run_settings, self.sample_rows, self.held, self.refresh = asked
        self.mappings, self.checks = mappings, []
        self.state = kit_state.connection_path(root, connection_id)
        self.kind = kit_names.route()["kinds"]["pipeline"]
        self.job, self.kit_run, self.left, self.say = None, None, 0, say

    def declarative(self):
        settings = kit_names.kit_settings()
        return self.source[kit_names.route()["source"]["resolved"]]["style"] in (settings["protocol_style"], settings["adapter_style"])

    def pipeline(self, entry: dict, values: dict) -> None:
        route = kit_names.route()
        kinds, keys = route["kinds"], route["source"]
        ids = {
            keys["connection"]: self.connection_id,
            keys["workspace"]: self.workspace,
            keys["lakehouse"]: self.items[kinds["lakehouse"]],
            keys["notebook"]: self.items[kinds["notebook"]],
        }
        resolved = self.source[keys["resolved"]]
        slot = entry[layout.names()["profiling_manifest"]["slot"]]
        text = kit_pipeline.definition(slot, resolved, ids, values)
        name = catalog_context.item(self.kind, self.root, route["pipeline_name"].format(name=route["name"], connection=self.connection_id))
        found = kit_items.deploy(self.work, self.workspace, [("pipeline", self.state, name, [kit_items.part(kit_names.pipeline()["part"], text)])], self.say)
        self.job = ("pipeline", found[self.kind], self.kind)
        names = layout.names()
        known = kit_state.item(self.state, self.kind).get(names["records"]["kit_run"])
        self.kit_run = self.work.decide(
            names["decisions"]["kit_source_run"],
            lambda: (known if not self.declarative() and not self.mappings else None) or request.source_run_id(self.connection_id),
        )
        kit_state.record(self.state, self.kind, **{names["records"]["kit_run"]: self.kit_run})

    def _ask(self, size_only: bool) -> dict:
        route = kit_names.route()
        lakehouse = self.items[route["kinds"]["lakehouse"]]
        joins = self.checks
        body = request.source_body(
            self.kit_run, self.workspace, lakehouse, self.source, self.run_settings, self.sample_rows, size_only, joins, self.held, self.refresh
        )
        file = request.source_request_file(self.kit_run, body)
        for _ in range(route["runs_at_most"]):
            result, adopted = kit_passes.ask_kit(
                self.work, self.workspace, lakehouse, self.kit_run, body, self.job, {route["run_parameter"]: self.kit_run}, file, True
            )
            if adopted is None:
                return result
            self.say(messages.texts()["kit_adopted"].format(job=adopted))
            if kit_result.belongs(result, self.kit_run, request.lakehouse_path(self.workspace, lakehouse, file)):
                return result
        raise ProjectError(
            messages.texts()["kit_unfinished"].format(source=self.source[route["source"]["name"]], run=self.kit_run, file=request.error_file(self.kit_run))
        )

    def _completed_plan(self, paged=False) -> dict:
        seen = set()
        for number in itertools.count(1):
            planned = self._ask(True)
            if planned.get(kit_names.route()["result"]["stage"]) != kit_names.kit_settings()["metadata_stage"]:
                return planned
            _, count = kit_result.progress(planned)
            recovery = planned.get("batch_progress")
            marker = count, tuple(recovery or ())
            if marker in seen or (not paged and recovery is None and number >= kit_names.route()["runs_at_most"]):
                break
            seen.add(marker)
        raise self._unfinished(self.source[kit_names.route()["source"]["name"]])

    def _unfinished(self, name: str) -> ProjectError:
        return ProjectError(messages.texts()["kit_unfinished"].format(source=name, run=self.kit_run, file=request.error_file(self.kit_run)))

    def plan(self) -> dict:
        planned = self._completed_plan(self.declarative())
        if self.declarative() and planned.get("protocol_error"):
            self.done()
            raise ProjectError(planned["protocol_error"])
        if self.declarative() or kit_result.stored(planned) is not None:
            return planned
        pairs, self.left = kit_relationships.planned_pairs(planned, request.join_cap(self.run_settings), self.mappings)
        self.checks = kit_relationships.checks_for_request(planned, self.mappings, pairs, planned=True)
        return self._completed_plan() if self.checks else planned

    def measure(self, name: str, plan: dict) -> dict:
        seen = set()
        runs = max(1, plan["measure_pass"]["by_kind"]["row_count"]) if "protocol_plan" in plan else kit_names.route()["runs_at_most"]
        for number in itertools.count(1):
            measured = self._ask(False)
            finished, count = kit_result.progress(measured)
            if finished:
                return measured
            recovery = measured.get("batch_progress")
            marker = count, tuple(recovery or ())
            if marker in seen or (recovery is None and number >= runs):
                break
            seen.add(marker)
        raise self._unfinished(name)

    def related(self, measured: dict) -> dict:
        if self.declarative():
            return kit_relationships.with_evidence(measured, kit_result.protocol_profile(measured), self.mappings, inventory_only=True)
        return kit_relationships.source_related(measured, self.left, request.join_cap(self.run_settings), self.mappings)

    def done(self) -> None:
        kit_state.record(self.state, self.kind, **{layout.names()["records"]["kit_run"]: None})
