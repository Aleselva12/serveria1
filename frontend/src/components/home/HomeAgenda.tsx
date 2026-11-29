import { ArrowUpRight, CalendarDays } from "lucide-react";
import { useEffect, useState } from "react";
import { calendarApi } from "../../services/calendarApi";
import { CALENDAR_ZONE, clock, dayLabel, dayStart, shiftDay } from "../../services/calendarTime";
import type { CalendarEvent } from "../../types/contracts";

const time = new Intl.DateTimeFormat("it-IT", {
  timeZone: CALENDAR_ZONE, hour: "2-digit", minute: "2-digit", second: "2-digit",
});

const date = new Intl.DateTimeFormat("sv-SE", {
  timeZone: CALENDAR_ZONE, year: "numeric", month: "2-digit", day: "2-digit",
});

export default function HomeAgenda({ connected }: { connected: boolean }) {
  const [today, setToday] = useState(() => date.format(new Date()));
  const [now, setNow] = useState(() => time.format(new Date()));
  const [agenda, setAgenda] = useState<{ day: string; events: CalendarEvent[] | null }>();
  useEffect(() => {
    const timer = window.setInterval(() => {
      const current = new Date();
      setNow(time.format(current));
      setToday(date.format(current));
    }, 1000);
    return () => window.clearInterval(timer);
  }, []);
  useEffect(() => {
    if (!connected) return;
    let live = true;
    async function load() {
      try {
        const events = await calendarApi.list(dayStart(today), dayStart(shiftDay(today, 1)), "");
        if (live) setAgenda({ day: today, events });
      } catch {
        if (live) setAgenda({ day: today, events: null });
      }
    }
    void load();
    const timer = window.setInterval(() => void load(), 60000);
    return () => { live = false; window.clearInterval(timer); };
  }, [connected, today]);

  const weekday = (new Date(today + "T12:00:00Z").getUTCDay() + 6) % 7;
  const events = agenda?.day === today ? agenda.events : undefined;
  return (
    <section className="home-ops-section" aria-labelledby="home-agenda-title">
      <header className="home-ops-heading">
        <h2 id="home-agenda-title"><CalendarDays size={16} aria-hidden="true" /> Il tuo tempo</h2>
        <a href="#calendar" aria-label="Apri Calendario"><ArrowUpRight size={15} aria-hidden="true" /></a>
      </header>
      <p className="home-ops-eyebrow">Ora italiana</p>
      <div className="home-ops-clock">{now}</div>
      <ol className="home-ops-week" aria-label="Settimana corrente">
        {["L", "M", "M", "G", "V", "S", "D"].map((name, i) => {
          const day = shiftDay(today, i - weekday);
          return <li key={day} aria-label={dayLabel(day)} aria-current={i === weekday ? "date" : undefined}>
            <span aria-hidden="true">{name}</span><strong>{Number(day.slice(-2))}</strong>
          </li>;
        })}
      </ol>
      <p className="home-ops-eyebrow">In programma oggi</p>
      {!connected || events === null ? <p className="v2-muted">Agenda non disponibile.</p> : events === undefined
        ? <p className="v2-muted">Caricamento agenda…</p> : events.length === 0
          ? <p className="v2-muted">Nessun appuntamento per oggi.</p>
          : <ul className="home-ops-agenda">{events.slice().sort((a, b) => Date.parse(a.start) - Date.parse(b.start)).slice(0, 3).map(event =>
            <li key={event.id}><span>{event.title}</span><small>{event.all_day ? "Tutto il giorno" : clock(event.start)}</small></li>
          )}</ul>}
    </section>
  );
}
