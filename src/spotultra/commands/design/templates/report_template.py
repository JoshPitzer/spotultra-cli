from functools import partial
from pathlib import Path

from .... import config
from ....core import settings
from ....core.catalog import content as catalog_content
from ....core.catalog import logos as catalog_logos
from ....core.catalog import records as catalog_records
from ....core.catalog import roots as catalog_roots
from ....core.catalog import templates as catalog_templates
from ....errors import ProjectError, SpecError
from ....exchange import layout
from ..example import arrangement as example_arrangement
from ..example import texts as example_texts
from . import assignments, from_example
from .preview import deploy

ACTIONS = ("new", "set", "default", "check", "preview", "asset", "logo")
MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["templates"]["report_template"]


def run(
    action: str | None,
    reference: str | None,
    name: str | None = None,
    source: str | None = None,
    default: bool = False,
    values: list[str] | None = None,
    file: str | None = None,
    workspace: str | None = None,
    replace: list | None = None,
    remove: str | None = None,
    staged: str | None = None,
    logo_name: str | None = None,
    args=None,
):
    root = catalog_roots.catalog_root()
    if logo_name and not (staged and action in ("new", "set")):
        raise ProjectError("--logo gives one of the catalog's logos to a template made from an example: use it on `new` or `set` with `--example <id>`")
    if action == "preview":
        return deploy.preview(root, reference, workspace, _keyed(replace), args=args)
    if action == "set" and staged and (values or file):
        raise ProjectError("report-template set takes `--example <id>` alone: it takes the page arrangement from the staged example again")
    found = example_arrangement.arrangement(root, staged) if staged and action in ("new", "set") else None
    with catalog_templates.template_lock(root):
        if action is None:
            return catalog_records.report_templates(root)
        if action == "check":
            return check(root, reference)
        if action == "logo":
            return logo(root, reference, file, default, bool(replace))
        if action == "new":
            copied = catalog_templates.locate_report_template(root, source)
            current = catalog_content.read_report_template(copied)
            problems = settings.problems_in(copied, current)
            if problems:
                copied_name = catalog_records.template_record(copied)[layout.names()["template_record"]["name"]]
                raise SpecError(_messages()["invalid_source"].format(name=copied_name, folder=copied.name, problems=config.listed(problems)))
            prepare = (
                partial(from_example.transfer, folder=copied, current=current, found=found, logo=from_example.logo_png(root, logo_name)) if found else None
            )
            made = catalog_templates.new_report_template(root, name, copied, default, prepare)
            made["next"] = example_texts.next_step("template_from_image" if found else "template_copy", template=made["report_template"])
            return made
        if not (reference or "").strip():
            raise ProjectError(f"report-template {action} names the template: its id or name; `spotultra report-template` lists them")
        folder = catalog_templates.locate_report_template(root, reference)
        if action == "default":
            return {**catalog_templates.set_default_report_template(root, folder), "name": catalog_records.template_record(folder)["name"]}
        if action == "asset":
            return asset(folder, file, remove, bool(replace))
        if found:
            chosen = from_example.logo_png(root, logo_name) if logo_name else None
            return {**from_example.arrange(folder, found, chosen), "next": example_texts.next_step("template_from_image", template=folder.name)}
        return settings.set_values(folder, assignments.parse(values or [], file))


def _keyed(values: list | None) -> list[str]:
    return [value if isinstance(value, str) else "" for value in values or []]


def logo(root: Path, name: str | None, file: str | None, default: bool, replace: bool) -> dict | list[dict]:
    name = (name or "").strip() or None
    if file:
        added = catalog_logos.add_logo(root, file, name, replace)
        if default:
            added.update(catalog_logos.set_default_logo(root, added["logo"]))
            added["logos"] = catalog_logos.logos(root)
        else:
            added["next"] = (
                f"`spotultra report-template logo {added['logo']} --default` makes it the logo a new template takes; "
                f"`--logo {added['logo']}` on `report-template new` or `set` with `--example` gives it to one template"
            )
        return added
    if default:
        if not name:
            raise ProjectError("report-template logo --default names the logo; `spotultra report-template logo` lists the catalog's logos")
        return catalog_logos.set_default_logo(root, name)
    if name:
        raise ProjectError("report-template logo <name> takes `--file <image>` to add that logo or `--default` to make it the default")
    return catalog_logos.logos(root)


def asset(folder: Path, file: str | None, remove: str | None, replace: bool) -> dict:
    if file and remove:
        raise ProjectError("report-template asset adds `--file <image>` or removes `--remove <name>`, not both")
    if file:
        added = catalog_content.add_asset(folder, file, replace)
        added["next"] = (
            f"name it: `spotultra report-template set {folder.name} --value theme.brand.logo={added['asset']}` for the logo the header or footer shows, "
            f"or `--value layout.canvas.background.image={added['asset']}` for the page background"
        )
        return added
    if remove:
        template = catalog_content.read_report_template(folder)
        used = [
            where
            for where, name in (
                ("theme.brand.logo", template["theme"].get("brand", {}).get("logo")),
                ("layout.canvas.background.image", template["layout"].get("canvas", {}).get("background", {}).get("image")),
            )
            if name == remove
        ]
        used += [
            f"layout.slots[{index}].header.{child['id']}.asset"
            for index, slot in enumerate(template["layout"].get("slots") or [])
            for child in slot.get("header", {}).get("items", [])
            if child.get("kind") == "image" and child.get("asset") == remove
        ]
        used += [
            f"layout.slots[{index}].navigation.selected_asset"
            for index, slot in enumerate(template["layout"].get("slots") or [])
            if slot.get("navigation", {}).get("selected_asset") == remove
        ]
        return catalog_content.remove_asset(folder, remove, used)
    return {**catalog_records.template_record(folder), "assets": sorted(catalog_content.read_assets(folder))}


def check(root: Path, reference: str | None) -> list[dict]:
    templates = catalog_records.report_templates_index(root).parent
    homes = (
        [catalog_templates.locate_report_template(root, reference)]
        if reference
        else [templates / t["report_template"] for t in catalog_records.report_templates(root)]
    )
    results = []
    for home in homes:
        try:
            problems = settings.problems_in(home)
        except ProjectError as e:
            problems = [str(e)]
        results.append({**catalog_records.template_record(home), "problems": problems})
    failed = [r for r in results if r["problems"]]
    if failed:
        keys, problems_key, text = layout.names()["template_record"], layout.names()["result"]["problems"], _messages()["check_failed"]
        raise SpecError(
            config.listed(text.format(name=r[keys["name"]], template=r[keys["report_template"]], problem=p) for r in failed for p in r[problems_key])
        )
    return [{**r, "ok": True} for r in results]
