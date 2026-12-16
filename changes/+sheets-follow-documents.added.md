A system's sheet now follows its documents: the table sends `refresh` for every change of the sheet's
own document, the ones embedded in it and its plugin's state documents, also when the sheet was opened
from the *Characters* drawer, and after a lost connection. The sheet's own changes bring no `refresh`,
except those that change the token it was opened for. Until now only a change of the token's data did.
