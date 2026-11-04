# SpotUltra catalog settings

Everything in this directory is a default the user may change. `spotultra catalog init` wrote it from SpotUltra's shipped defaults; from then on SpotUltra reads these files, and only these, at run time. A concern that fits one file is one file here; a concern with many parts gets its own directory.

```
naming-conventions.yaml   how deployed items are named from the project name: one pattern per kind over {name}
                          (semantic_model, report, discovery, probe); {requirement} is also available
```

Edit a file to change a default. A concern that is missing is an error, not a fallback.
