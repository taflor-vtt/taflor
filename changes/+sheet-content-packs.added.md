A system's sheet can read the files of the content plugins made for its system that the game has
switched on, also those installed into one game only. The sheet protocol v1 has `hello.caps`,
`hello.content` and the request `content.get`, the page config marks these plugins with `content`, and
`taflor-sheet.js` has `sheet.content` and `sheet.getContent(plugin, path)`. The testkit's new
`fakeSheetTable` runs a sheet page against the table's side of the protocol.
