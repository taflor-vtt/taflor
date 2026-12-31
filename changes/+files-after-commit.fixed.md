An uploaded or duplicated file is no longer deleted when the server fails right after saving the object,
for example because Redis can't be reached. The object used to stay on the table without its file.
