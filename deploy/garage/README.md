# Garage

Il servizio di esempio usa un account dedicato cora. Adattare utente e gruppo con un override locale e verificare i permessi di accesso a Docker e al mount SSHFS. Installare garage_host.py come /usr/local/lib/cora-garage.py e dual.py nella stessa directory. La directory di stato è ~/.local/share/cora-garage dell'utente del servizio.

Prima di aggiornare creare /etc/cora/garage.env fuori dal repository. Impostare CORA_GARAGE_MOUNT al percorso assoluto del mount e CORA_GARAGE_SOURCE al nome esatto della sorgente mostrato da findmnt -no SOURCE sul mount. Senza sorgente corrispondente il NAS risulta offline. I modelli risiedono sotto Modelli/Ollama.

Per il caricamento nativo impostare CORA_NATIVE_ROOT alla directory che contiene llama-vulkan e qwen4-gguf. Prima di abilitare trasferimenti controllare lo stato del NAS e dei socket con l'account del servizio.
