## Report project

This project holds a report only. `spotultra.yaml` names the deployed semantic model (`model`, and `model_workspace` when it is in another workspace); there is no model.yaml and no checks.yaml, and nothing here builds, deploys or refreshes the model.

1. `spotultra dictionary` reads the deployed model's tables, columns, measures and relationships into `dictionary.md`. That file is the model as far as this project is concerned: use only the fields it lists, spelled as listed. For a column's values (a filter or default scope), run `spotultra query "VALUES(Table[Column])"`.
2. Write `report.yaml` (shape above). Its `name` defaults to the catalog's naming convention over the project name (`{name} Report` by default), and `check` holds it to that, so two report projects on one model get two reports.
3. `spotultra check` resolves every field against the deployed model (it reads the model live). `spotultra ship` deploys the report bound to that model and verifies every visual; `ship --from report` is implied.
4. Done when there are no visual errors; `ship` ends with the review handover. An empty visual is not a failure: confirm it is empty for a data reason and say so in your hand-back.
