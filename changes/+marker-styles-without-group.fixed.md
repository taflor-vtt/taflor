A bundled or host plugin whose marker styles name no group the server knows no longer stops every
marker on the table. Only markers of these styles are refused, and `manage.py check` names them with
the new warning `taflor_server.W002`. New markers without a style stay `markers:pin` and
`markers:fire`, even if another plugin's styles load first.
