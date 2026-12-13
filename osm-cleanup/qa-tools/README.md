# QA tools for MAID task lists

Bun/TypeScript tools that build MAID task lists ([Maid](https://github.com/osm-editor-kit/maid), format `packages/tasks/FORMAT.md`) for the cleanup projects in `osm-cleanup/`. Each topic has its own folder here with its scripts; the finished lists and their README go to `osm-cleanup/<topic>-<yyyy-mm>/`.

| Folder     | Content                                                                                                                                                          |
| ---------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `lib/`     | shared code: inputs, DuckDB, the ways of the network (Datensatz B), Mapillary images, Maid file and links, time estimate, packages of about 12 hours by district |
| `serve.ts` | serves the lists on this computer and prints Maid links with the view of each list                                                                               |

```bash
cd osm-cleanup/qa-tools
bun install
bun run check   # type check, lint, format, tests
```

Inputs and caches of a topic stay in `<topic>/data/` (not versioned, listed in `osm-cleanup/.gitignore`). Keys go into `osm-cleanup/qa-tools/.env` (not versioned): `ATLAS_API_KEY_PRODUCTION` for the TILDA exports, `MAPILLARY_TOKEN` for the Mapillary Graph API. Outputs of this repository are read in place (`lib/paths.ts`: Datensatz B and C, the Detailnetz in `data/`). The ways of the network are the ways Datensatz B names (`lib/network.ts`): only those are matched and delivered.
