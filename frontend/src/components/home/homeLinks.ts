import {
  AudioLines, CalendarDays, Contact, Files, Images, Mail, MessageSquare,
  ClipboardList, Network, PanelsTopLeft, ReceiptText, Workflow, Bell, Activity, Code2,
  type LucideIcon,
} from "lucide-react";

type HomeLink = {
  id: string;
  label: string;
  icon: LucideIcon;
  caption?: string;
} & ({ href: string; serviceId?: never } | { href?: never; serviceId: string });

export const HOME_LINKS = [
  { id: "chat", caption: "Conversazioni con Cora", label: "Chat", icon: MessageSquare, href: "#chat" },
  { id: "files", caption: "Server e Libreria IA", label: "File", icon: Files, href: "#files" },
  { id: "calendar", caption: "Agenda e appuntamenti", label: "Calendario", icon: CalendarDays, href: "#calendar" },
  { id: "mail", caption: "Account e riepiloghi", label: "Mail", icon: Mail, href: "#mail" },
  { id: "audio", caption: "Registrazioni e trascrizioni", label: "Audio", icon: AudioLines, href: "#audio" },
  { id: "photos", caption: "Foto in Immich", label: "Foto", icon: Images, href: "#photos" },
  { id: "push-settings", label: "Notifiche push", icon: Bell, href: "#settings/notifiche" },
  { id: "architecture", caption: "Agenti, modelli e servizi", label: "Architettura", icon: Network, href: "#architecture" },
  { id: "automations", caption: "Flussi e routine programmate", label: "Automazioni", icon: Workflow, href: "#automations" },
  { id: "activity", label: "Attività IA", caption: "Esecuzioni e tracce", icon: Activity, href: "#system/attivita" },
  { id: "code", label: "Programmatore", caption: "Workspace di sviluppo", icon: Code2, href: "#code" },
  { id: "notifications", label: "Notifiche", caption: "Avvisi e decisioni", icon: Bell, href: "#notifications" },
] satisfies readonly HomeLink[];

export const HOME_PROGRAM_LINKS = [
  { id: "clienti", label: "Clienti", icon: Contact, serviceId: "clienti" },
  { id: "preventivi", label: "Preventivi", icon: ReceiptText, serviceId: "preventivi" },
  { id: "controllo-ordini", label: "Controllo Ordini", icon: ClipboardList, serviceId: "controllo_ordini" },
  { id: "magazzino-tele", label: "Magazzino Tele", icon: PanelsTopLeft, serviceId: "magazzino_tele" },
] satisfies readonly HomeLink[];

export function serviceLink(value?: string) {
  if (!value || !/^https?:\/\/[^\s]+$/i.test(value)) return undefined;
  try {
    const url = new URL(value);
    return url.username || url.password ? undefined : url.href;
  } catch {
    return undefined;
  }
}
