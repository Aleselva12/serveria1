"""Lossless per-page references and a reproducible report, built from owner-visible records."""

from datetime import datetime


def project(messages, events, status, episode=None):
    timeline = [{"at": str(m["created_at"]), "id": str(m["id"]), "kind": m["role"]} for m in messages]
    operations = {}
    for event in events:
        payload = event.get("payload") or {}
        timeline.append({"at": str(event.get("timestamp", "")), "id": str(event["id"]), "kind": event["type"]})
        if event["type"] == "operation.committed" and payload.get("operation_id"):
            operations[payload["operation_id"]] = {
                "capability": payload.get("capability_id"), "status": payload.get("status"),
                "event": str(event["id"]), "effect": payload.get("effect"),
            }
    timeline.sort(key=lambda t: datetime.fromisoformat(t["at"]).timestamp() if t["at"] else 0)
    request = next((m["content"] for m in messages if m["role"] == "user"), None)
    answer = next((m["content"] for m in reversed(messages) if m["role"] == "assistant"), None)
    return {"timeline": timeline, "derived": {
        "status": status, "request": request[:240] if request else None,
        "answer": answer[:420] if answer else None,
        "episode_id": str(episode["id"]) if episode else None,
        "operations": list(operations.values()),
        "attention": [op["event"] for op in operations.values() if op["status"] != "succeeded"],
    }}
