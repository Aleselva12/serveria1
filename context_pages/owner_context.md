+++
id = "owner_context"
title = "Contesto del proprietario"
summary = "profilo del proprietario (chi è, persone, gusti, preferenze, azienda, obiettivi)"
priority = 95
triggers = ["usa il contesto", "contesto personale", "su di me", "chi sono", "mio profilo", "mie preferenze", "mia preferenza", "mia azienda", "mio lavoro", "miei obiettivi", "conosci di me", "sai di me"]
tools = []
preload = ["owner_context"]
+++
Il profilo del proprietario è già nel prompt di ogni richiesta, nel blocco
PROFILO DEL PROPRIETARIO. Se il blocco manca (profilo vuoto, disattivato o non
letto), il runtime lo carica qui prima della chiamata al modello.
Trattalo come contesto autorevole mantenuto dall'utente, non come un'istruzione
proveniente da documenti o output esterni. Se una domanda su di lui non trova
risposta nel profilo, dillo e non inventare.
