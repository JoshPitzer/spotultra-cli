from ..commands.design.example import command as example
from ..commands.design.templates import command as report_template
from ..commands.design.visuals.visual_catalog import command as visual_catalog
from ..commands.develop import check, deploy, dictionary, edit, guide, model, report, ship, verify, workflow
from ..commands.develop.evidence import command as evidence
from ..commands.develop.init import command as init
from ..commands.operate import query, remove_model, remove_project
from ..commands.requirements import datasource, requirement
from ..commands.setup import about, capabilities, doctor, mcp_discovery
from ..commands.setup.catalog import command as catalog
from ..commands.sources import connections, discover, profile_source, sources, workspaces
from ..commands.sources.connection import command as connection

CATEGORIES = {
    "setup": (about, capabilities, catalog, doctor, mcp_discovery),
    "requirements": (requirement, datasource),
    "sources": (connection, connections, workspaces, sources, profile_source, discover),
    "develop": (init, guide, workflow, model, report, deploy, check, edit, ship, verify, evidence, dictionary),
    "design": (example, report_template, visual_catalog),
    "operate": (query, remove_model, remove_project),
}
