import {
  AudioLines, CalendarDays, Files, Images, Mail, MessageSquare,
  Network, PanelsTopLeft, ReceiptText, Workflow, Bell,
  type LucideIcon,
} from "lucide-react";

type HomeLink = {
  id: string;
  label: string;
  icon: LucideIcon;
} & ({ href: string; serviceId?: never } | { href?: never; serviceId: string });

export const HOME_LINKS: readonly HomeLink[] = [
  { id: "chat", label: "Chat", icon: MessageSquare, href: "#chat" },
  { id: "files", label: "File", icon: Files, href: "#files" },
  { id: "calendar", label: "Calendario", icon: CalendarDays, href: "#calendar" },
  { id: "mail", label: "Mail", icon: Mail, href: "#mail" },
  { id: "audio", label: "Audio", icon: AudioLines, href: "#audio" },
  { id: "photos", label: "Foto", icon: Images, href: "#photos" },
  { id: "push-settings", label: "Notifiche push", icon: Bell, href: "#settings/notifiche" },
  { id: "architecture", label: "Architettura", icon: Network, href: "#architecture" },
  { id: "automations", label: "Automazioni", icon: Workflow, href: "#automations" },
  { id: "immich", label: "Immich", icon: Images, serviceId: "immich" },
  { id: "nextcloud", label: "Nextcloud", icon: Files, serviceId: "nextcloud" },
  { id: "magazzino-tele", label: "Magazzino Tele", icon: PanelsTopLeft, serviceId: "magazzino_tele" },
  { id: "preventivi", label: "Preventivi", icon: ReceiptText, serviceId: "preventivi" },
  { id: "n8n", label: "n8n", icon: Workflow, serviceId: "n8n" },
];

export function serviceLink(value?: string) {
  if (!value || !/^https?:\/\/[^\s]+$/i.test(value)) return undefined;
  try {
    return new URL(value).href;
  } catch {
    return undefined;
  }
}
