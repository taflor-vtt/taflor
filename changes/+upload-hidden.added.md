The upload dialog has *Hide from players*. Players get neither the new object nor its file until the
game master shows it. The upload endpoint takes the field `hidden` for it. The dialog only opens
where a library of the table can keep content (`keep_kinds`), as on the standalone server. Other
hosts can add a hidden file with `api.create_file_object(..., hidden=True)`.
