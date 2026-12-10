# SurfaceAI suggestions for the smoothness list (experiment, stopped)

This folder holds an experiment that we do not continue. The idea: classify the Mapillary images of each task of the smoothness list with the SurfaceAI models, put the suggested value into the task description and sort the list by how certain the suggestion is. The task list still reads `smoothness/data/surfaceai.csv` when the file is there (see the smoothness README), but nothing in the normal run writes it.

## Why it is stopped

- A suggestion saves the mapper little. In the earlier SurfaceAI test the prediction had the same class as the mapper on 69 % of the ways. So the mapper has to look at the images of every task anyway, and that is the part that takes the time.
- The run is slow and did not finish: 5,186 of 17,704 task images are classified (2026-11-19). The control set and the evaluation never ran on a full result, so there is no measured agreement for these lists.
- A pilot with Claude Haiku on 60 control ways (same images) was worse: 28 % the same class, and none of the ways with `bad` in OSM was rated bad.

## What is here

| File                        | Purpose                                                                                                                                                                                                                                                                                          |
| --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `classify.py`               | classifies the images of a task list with the models of the SurfaceAI repository (read only, expected next to this repository; `--surfaceai=<path>`), one row per image in `data/surfaceai/classifications.sqlite`; a second run does only the missing images. Needs `MAPILLARY_TOKEN` in `.env` |
| `pyproject.toml`, `uv.lock` | Python environment for `classify.py` (`uv run --project smoothness/surfaceai …`)                                                                                                                                                                                                                 |
| `control.ts`                | control set: ways of the same types that do have an own `smoothness`, as a task list                                                                                                                                                                                                             |
| `suggest.ts`                | one suggestion per task from the image predictions, with tests                                                                                                                                                                                                                                   |
| `aggregate.ts`              | writes `data/surfaceai.csv` for the task list                                                                                                                                                                                                                                                    |
| `evaluate.ts`               | agreement of the suggestions with the OSM values of the control set                                                                                                                                                                                                                              |
| `wire.ts`                   | how a suggestion would change a task (suggested option first, its image first)                                                                                                                                                                                                                   |

The data (`smoothness/data/surfaceai/`) stays local and is not in the repository.
