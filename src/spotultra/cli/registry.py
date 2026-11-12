from ..commands.design.example import command as example
from ..commands.design.templates import command as report_template
from ..commands.design.visuals import visual_catalog
from ..commands.develop import check, deploy, dictionary, edit, evidence, guide, init, model, report, ship, verify, workflow
from ..commands.operate import inspect, query, refresh, remove_model, schedule
from ..commands.requirements import datasource, requirement
from ..commands.setup import about, auth, capabilities, catalog
from ..commands.sources import connection, connections, discover, sources

CATEGORIES = {
    "setup": (about, capabilities, catalog, auth),
    "requirements": (requirement, datasource),
    "sources": (connection, connections, sources, discover),
    "develop": (init, guide, workflow, model, report, deploy, check, edit, ship, verify, evidence, dictionary),
    "design": (example, report_template, visual_catalog),
    "operate": (refresh, inspect, query, schedule, remove_model),
}
