# Cut point

Taflor's server (`server/taflor_server/`) started as PhaseSix's virtual table app
(`phasesix/apps/table`). Its history up to the cut was carried over with `git filter-repo`.

- PhaseSix commit: `5150f653ac866b81d49a4cb4a2ad62d0f9c1223f` (PhaseSix `main`, 2026-12-05 13:50 +0100,
  "Merge SAS14: table README and comments point only at files that exist")
- Cut on: 2026-12-05
- In Taflor this commit is `288d1e5` ("Merge SAS14: …"), brought in by the merge
  "Import the history of PhaseSix apps/table as server/taflor_server".

The cut ran in a fresh clone (`git clone --no-local`), never in a PhaseSix checkout:

```
git filter-repo --path phasesix/apps/table/ \
    --path-rename phasesix/apps/table/:server/taflor_server/
git filter-repo --force --invert-paths \
    --path server/taflor_server/static/table/sandbox/region.jpg \
    --path server/taflor_server/static/table/dev-media/drone.ogg \
    --path server/taflor_server/static/table/dev-media/scene.webm
```

(git-filter-repo a40bce548d2c, run through `uvx git-filter-repo`.) The second pass leaves out
three assets of unknown source in every commit; `docs/assets.md` lists them and their stand-ins. Commit authors, dates and
messages are unchanged; only commits that touched `phasesix/apps/table` remain, so commit hashes
differ from PhaseSix's. `git log --follow` on a file under `server/taflor_server/` shows its
PhaseSix history.

After the cut:

- PhaseSix's `apps.table` is frozen for features (bug fixes only). Each of its commits after
  `5150f653` gets ported to Taflor by hand (SPEC §14).
- The Python package is `taflor_server`; the Django app label stays `table`, so migrations and
  database tables keep their names.
- The T24 perf harness was never committed in PhaseSix; it was copied in without history to
  `server/taflor_server/tools/perf/` (see the README there).
