import { Save, UserRound } from "lucide-react";
import { usePermanentContext } from "../services/usePermanentContext";

// Same default as CORA_OWNER_PROFILE_CHARS: beyond it the prompt receives a cut profile.
export const PROFILE_LIMIT = 2000;

const PLACEHOLDER = `Chi sono: …
Lavoro: …
Persone: …
Tempo libero (giochi, serie, musica, sport, hobby): …
Gusti e cose da evitare: …
Come voglio le risposte: …`;

// The one editor of the owner profile (system_context), shown in Settings and in Memory.
export default function OwnerProfile({ connected = true }: { connected?: boolean }) {
  const { content, updatedAt, version, saving, error, edit, save, reload } = usePermanentContext(connected);
  const length = content.trim().length;
  return (
    <section id="memory-profile" tabIndex={-1} className="memory-card owner-profile-card">
      <div className="memory-card-head compact">
        <div className="memory-card-icon"><UserRound size={18} /></div>
        <div>
          <div className="memory-kicker">PROFILO · SEMPRE PRESENTE</div>
          <h2>Il tuo profilo</h2>
          <p>
            Cora lo legge in ogni richiesta e in tutti i canali: chat, Programmatore, Mail,
            Ricerca, Audio e Struttura. Scrivi chi sei, le persone che nomini, gusti e
            preferenze. Sono informazioni, non permessi.
          </p>
        </div>
      </div>
      <div className="manual-memory-form">
        <textarea aria-label="Profilo del proprietario" className="settings-context-textarea" value={content}
          onChange={event => edit(event.target.value)} rows={10} placeholder={PLACEHOLDER} />
        <small className={length > PROFILE_LIMIT ? "connection-error" : undefined}>
          {length} / {PROFILE_LIMIT} caratteri
          {length > PROFILE_LIMIT ? " · oltre il limite Cora ne legge solo l'inizio" : ""}
          {version !== null ? " · versione " + version : ""}
          {updatedAt ? " · " + new Date(updatedAt).toLocaleString("it-IT") : version === null ? " · non ancora caricato" : ""}
        </small>
        {error && <div className="connection-error" role="alert">{error}{" "}
          <button className="text-button" disabled={saving} onClick={() => void reload()}>Ricarica salvato</button></div>}
        <button className="memory-add-button" disabled={!connected || saving || version === null} onClick={() => void save()}>
          <Save size={15} /> {saving ? "Salvataggio…" : "Salva profilo"}
        </button>
      </div>
    </section>
  );
}
