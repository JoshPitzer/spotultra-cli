# What SpotUltra is and where it is going

SpotUltra builds Power BI semantic models and interactive reports from a business requirement and the source system's documentation, for any data source. It is a command-line tool that a client agent drives: the agent reads what SpotUltra prints, writes small YAML specs, and runs the next command. Power BI does the data work and the validation.

## Who uses it

A user works with the client agent they already have: Claude Code, or any agent that can run a shell command and use an MCP server. The client agent installs SpotUltra on their machine through the optional `setup/cli` section of the Spotultra MCP's setup, and runs both. The user signs in to the Spotultra MCP with their own Microsoft Entra account; SpotUltra builds locally and has the Spotultra MCP deploy to their workspaces with their permissions and bind models to the shared connections they can already see. Neither handles credentials.

The user brings two things: a business requirement, in whatever form it arrives (a document, a ticket export, an email, a PDF, their own words), and the documentation of the source system the requirement draws on. SpotUltra turns those into deployed, refreshed, verified items and hands back a link to review.

## Two agents, one catalog

Everything SpotUltra is given and everything it builds lives in a catalog, the `catalog` folder of the Spotultra MCP's data folder. The agent the user talks to is the orchestrator: it keeps the catalog, extracts the requirement and the source documentation into the catalog's structure, answers the questions SpotUltra asks (which workspace, which connection), creates the project, and then hands the build to a fresh subagent with only the Brief that `spotultra catalog` prints. The builder reads the authoring guide and builds. Its context never includes the orchestrator's conversation, which keeps the cost of a build flat whatever came before it.

`spotultra catalog` is the one command the orchestrator needs: a read-only report of where everything stands and the single next step. The ladder of next steps is data (`src/spotultra/data/catalog/next.yaml`), so the product's guidance to agents changes without code.

## Prototype first, then production

The first delivery is always a prototype. The build confirms that the model deploys and refreshes and that the report deploys and every visual verifies, then stops. No figures are confirmed against the documentation, nothing is reconciled, no refresh schedule is set, and the hand-back carries no numbers, because the user reviews the real report in the Power BI service. Hardening before the stakeholders have seen the design would spend tokens and time on something that will change.

Once the design is agreed, `spotultra workflow production` on the model project starts hardening: documented control totals and the requirement's decisions become checks that every ship runs, and a refresh schedule is set when the requirement names one.

## What is built, and what is being built toward

Built and exercised end to end:

- The catalog with requirements, data sources, connections, projects, settings and an inventory of what has been deployed.
- Extraction of requirements and source documentation into a fixed structure of kinds, validated with positioned errors, so the rest of SpotUltra works from one shape whatever the raw material looked like.
- Probing a connection and profiling what it can see, once, under the connection, reused by every project that reads through it.
- Separate projects for the semantic model and for each interactive report, the report bound to the deployed model, with names from a convention the user owns.
- The orchestrator-to-builder handoff with a Brief that is a complete instruction on its own.

Being built toward:

- Report templates as catalog settings that a project chooses by id, so a user's house style for colours, fonts, layout and the visual vocabulary is data they own, with several templates side by side. The client agent creates and changes templates through `spotultra report-template`, validated on every write, previews them on a synthetic report, and a project names the one it builds with. The layout is data: where the title, logo, navigation, filters, figures and footer sit, how they wrap, a page background. What remains is the rest of a user's preferences, chart by chart, and the builder's spec thinning to content alone.
- The `catalog` step that walks an agent through building a house style from a user's words or a screenshot, and maintaining the other settings the same way; nothing in the catalog is edited by a person. The screenshot half exists: `spotultra example` keeps the images a user shares and layers each into canvas, background, header, navigation, figures, slicers, chart area and controls, which the agent confirms by eye and reviews. What remains is turning a reviewed example into a template's layout and theme values.
- A published package on PyPI, installed with `pip install spotultra`.

Nothing here supports building outside a catalog: every project has a folder named by its GUID in the catalog, which holds its work folder, whether its files are there or in another directory the user chose; a project without it is refused.
