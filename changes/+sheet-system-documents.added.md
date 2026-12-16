The sheets of a system can list, read, change and create the other documents of their system, with the
rights of whoever has them open. The system's manifest asks for it with the new permission `documents`,
which the admin sees at install. Older Taflor versions refuse a manifest with it. The sheet protocol v1
has the cap `docs`, `hello.docs`, the requests `doc.list` and `doc.create`, and `docs` in `refresh`.
`taflor-sheet.js` has `sheet.docs`, `sheet.list` and `sheet.create`.
