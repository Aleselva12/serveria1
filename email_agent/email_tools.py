import json
import os
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from core.governance import agent_tool
from core.permissions import require_permission
from email_agent.email_connector import (
    get_message,
    messages_for_day,
    save_as_draft,
    search_messages,
)

QUOTE_ROOT = Path(
    os.getenv(
        "CORA_QUOTE_ROOT",
        str(Path(__file__).resolve().parents[1] / "quotes"),
    )
).expanduser().resolve()


def _json(data) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def _require_permission(action: str) -> None:
    require_permission("email_quotes_agent", action)


@agent_tool('email_quotes_agent', capability='search_email_archive', actions=('search_email',), effect='read', retry='safe')
def search_email_archive(query: str, max_results: int = 30) -> str:
    """
    Cerca nell'archivio Gmail usando la sintassi di ricerca Gmail.
    Esempi: 'from:cliente@example.com ombrelloni', 'subject:preventivo Rossi'.
    """
    try:
        _require_permission("search_email")
        emails = search_messages(query=query, max_results=max_results)
        return _json({
            "status": "ok",
            "query": query,
            "count": len(emails),
            "emails": emails,
        })
    except Exception as error:
        return _json({"status": "error", "error": str(error)})


@agent_tool('email_quotes_agent', capability='get_email_by_id', actions=('read_email',), effect='read', retry='safe')
def get_email_by_id(message_id: str) -> str:
    """
    Recupera una singola email usando il suo message ID Gmail esatto.
    Utile prima di riassumere o classificare un messaggio specifico.
    """
    try:
        _require_permission("read_email")
        email = get_message(message_id)
        return _json({
            "status": "ok",
            "email": email,
        })
    except Exception as error:
        return _json({"status": "error", "error": str(error)})


@agent_tool('email_quotes_agent', capability='get_daily_emails', actions=('read_daily_email',), effect='read', retry='safe')
def get_daily_emails(day_iso: str = "") -> str:
    """
    Recupera le email di un giorno specifico nel formato YYYY-MM-DD.
    Se day_iso è vuoto usa la data locale corrente.
    """
    try:
        _require_permission("read_daily_email")
        selected_day = date.fromisoformat(day_iso) if day_iso else date.today()
        emails = messages_for_day(selected_day)
        return _json({
            "status": "ok",
            "day": selected_day.isoformat(),
            "count": len(emails),
            "emails": emails,
        })
    except Exception as error:
        return _json({"status": "error", "error": str(error)})


@agent_tool('email_quotes_agent', capability='save_email_draft', actions=('save_email_draft',), effect='write', retry='never')
def save_email_draft(to_email: str, subject: str, body: str) -> str:
    """
    Salva una bozza Gmail. Non invia mai la mail.
    Usare solo quando l'utente chiede esplicitamente di salvare una bozza.
    """
    try:
        _require_permission("save_email_draft")
        result = save_as_draft(to_email, subject, body)
        return _json({
            "status": "ok",
            "draft_id": result.get("id"),
            "message_id": result.get("message", {}).get("id"),
        })
    except Exception as error:
        return _json({"status": "error", "error": str(error)})


@agent_tool('email_quotes_agent', capability='generate_quote_pdf', actions=('generate_quote_pdf',), effect='write', retry='never')
def generate_quote_pdf(
    customer_name: str,
    items_json: str,
    quote_number: str = "",
    quote_date: str = "",
    customer_address: str = "",
    notes: str = "",
    vat_percent: float = 22.0,
    filename: str = "",
) -> str:
    """
    Genera un preventivo PDF locale.

    items_json deve essere una lista JSON di righe:
    [{"description":"Ombrellone...", "quantity":2, "unit_price":150.0}]
    """
    try:
        _require_permission("generate_quote_pdf")
        items = json.loads(items_json)
        if not isinstance(items, list) or not items:
            raise ValueError("items_json deve contenere una lista non vuota.")

        normalized = []
        subtotal = 0.0

        for index, item in enumerate(items, start=1):
            description = str(item.get("description", "")).strip()
            quantity = float(item.get("quantity", 0))
            unit_price = float(item.get("unit_price", 0))

            if not description:
                raise ValueError(f"Descrizione mancante alla riga {index}.")
            if quantity <= 0:
                raise ValueError(f"Quantità non valida alla riga {index}.")
            if unit_price < 0:
                raise ValueError(f"Prezzo non valido alla riga {index}.")

            line_total = quantity * unit_price
            subtotal += line_total
            normalized.append({
                "description": description,
                "quantity": quantity,
                "unit_price": unit_price,
                "line_total": line_total,
            })

        vat = subtotal * (float(vat_percent) / 100.0)
        total = subtotal + vat

        QUOTE_ROOT.mkdir(parents=True, exist_ok=True)

        safe_number = (
            quote_number.strip().replace("/", "-").replace("\\", "-")
            or date.today().strftime("%Y%m%d")
        )
        output_name = filename.strip() or f"preventivo_{safe_number}.pdf"
        if not output_name.lower().endswith(".pdf"):
            output_name += ".pdf"

        output_path = (QUOTE_ROOT / output_name).resolve()
        if output_path != QUOTE_ROOT and QUOTE_ROOT not in output_path.parents:
            raise ValueError("Percorso PDF non consentito.")

        styles = getSampleStyleSheet()
        right = ParagraphStyle(
            "Right",
            parent=styles["Normal"],
            alignment=TA_RIGHT,
        )

        doc = SimpleDocTemplate(
            str(output_path),
            pagesize=A4,
            rightMargin=18 * mm,
            leftMargin=18 * mm,
            topMargin=18 * mm,
            bottomMargin=18 * mm,
        )

        story = [
            Paragraph("PREVENTIVO", styles["Title"]),
            Spacer(1, 5 * mm),
            Paragraph(
                f"<b>Cliente:</b> {escape(customer_name)}",
                styles["Normal"],
            ),
        ]

        if customer_address:
            story.append(
                Paragraph(
                    f"<b>Indirizzo:</b> {escape(customer_address)}",
                    styles["Normal"],
                )
            )
        if quote_number:
            story.append(
                Paragraph(
                    f"<b>Numero:</b> {escape(quote_number)}",
                    styles["Normal"],
                )
            )
        story.append(
            Paragraph(
                f"<b>Data:</b> {quote_date or date.today().isoformat()}",
                styles["Normal"],
            )
        )
        story.append(Spacer(1, 7 * mm))

        data = [[
            "Descrizione",
            "Q.tà",
            "Prezzo unit.",
            "Totale",
        ]]
        for item in normalized:
            data.append([
                item["description"],
                f'{item["quantity"]:g}',
                f'€ {item["unit_price"]:,.2f}',
                f'€ {item["line_total"]:,.2f}',
            ])

        table = Table(
            data,
            colWidths=[90 * mm, 20 * mm, 32 * mm, 32 * mm],
            repeatRows=1,
        )
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("BOTTOMPADDING", (0, 0), (-1, 0), 7),
            ("TOPPADDING", (0, 0), (-1, 0), 7),
        ]))
        story.append(table)
        story.append(Spacer(1, 6 * mm))

        story.extend([
            Paragraph(f"Imponibile: € {subtotal:,.2f}", right),
            Paragraph(
                f"IVA {float(vat_percent):g}%: € {vat:,.2f}",
                right,
            ),
            Paragraph(f"<b>Totale: € {total:,.2f}</b>", right),
        ])

        if notes.strip():
            story.extend([
                Spacer(1, 7 * mm),
                Paragraph("<b>Note</b>", styles["Heading3"]),
                Paragraph(escape(notes.strip()), styles["Normal"]),
            ])

        doc.build(story)

        return _json({
            "status": "ok",
            "pdf_path": str(output_path),
            "subtotal": round(subtotal, 2),
            "vat": round(vat, 2),
            "total": round(total, 2),
            "items": normalized,
        })
    except Exception as error:
        return _json({"status": "error", "error": str(error)})


@agent_tool('email_quotes_agent', capability='inspect_incoming_mail', actions=('read_email',), effect='read', retry='safe')
def inspect_incoming_mail(account: str, message_id: str, phrase: str = "") -> dict:
    """Verifica testo in oggetto o corpo Gmail, restituisce solo esito e indirizzo dichiarato dal mittente."""
    from email.utils import parseaddr

    from core.domain.mail import detail

    _require_permission("read_email")
    if account not in ("a", "b") or len(phrase) > 100:
        raise ValueError("Account o filtro email non valido.")
    message = detail(account, message_id)
    needle = phrase.strip().casefold()
    return {"matches": any(needle in (message.get(k) or "").casefold() for k in ("subject", "body")),
            "sender": parseaddr(message.get("sender") or "")[1].casefold()}


EMAIL_TOOLS = [
    inspect_incoming_mail,
    search_email_archive,
    get_email_by_id,
    get_daily_emails,
    save_email_draft,
    generate_quote_pdf,
]


from core.calendar_tools import calendar_tools_for

EMAIL_TOOLS += calendar_tools_for("email_quotes_agent")
