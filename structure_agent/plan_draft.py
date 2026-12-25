"""Draft only from the research agent's selected evidence, with no tool binding."""

from core.permissions import require_permission


def draft(objective, evidence, infer):
    require_permission("structure_agent", "create_evaluation")
    result, model = infer(
        "structure",
        "Produci una breve bozza in italiano che risponda all’obiettivo usando esclusivamente "
        "i passaggi forniti. Non inventare dati, fonti o azioni. Restituisci solo JSON "
        '{"draft":"testo della bozza","ids":[1]} con i numeri interi dei passaggi utilizzati.',
        {"obiettivo": objective, "passaggi": evidence},
    )
    text, ids = result.get("draft"), result.get("ids")
    if (
        not isinstance(text, str)
        or not 1 <= len(text.strip()) <= 3000
        or not isinstance(ids, list)
        or not ids
        or any(type(i) is not int or i not in evidence for i in ids)
    ):
        raise ValueError("Bozza non verificabile")
    return text.strip(), list(dict.fromkeys(ids)), model
