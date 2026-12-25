"""Idle memory review. No external calls, no edits to an existing card."""
import json
import os
import re
import threading
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from core.domain.hybrid_memory import _CLEAR, _CLOSING, eligible, review_question, topics
from core.domain.memory_library import CardCreate, _save_card
from core.infra.database import db_connection

STATE = Path(os.getenv("CORA_KEEPER_STATE", "/state/memory-keeper.json"))
STOP = threading.Event()
THREAD = None
ROME = ZoneInfo("Europe/Rome")
NOISE = set("vorrei sapere facciamo procediamo vedere grazie possiamo procedere perfetto usare lavoro lavori questo quello anche server serve quando quanto fatto fare essere delle nella dentro prima abbiamo problema ancora allora meglio tutto sempre".split())
SECRET = re.compile(r"(?i)\b(?:login|accesso|codice|riservat\w*|privat\w*|autenticazione|telefono|indirizzo|credito|passw\w*)\b|[0-9]{5,}|[0-9]+(?:\.[0-9]+){3}|[/\\]")
NEG = re.compile(r"\b(?:non|mai|escludere|evitare|annullato|invece|sostituire)\b",re.I)
IDEA = re.compile(r"\b(?:potremmo|proposta|idea|sarebbe utile|da provare|rimandiamo|in futuro)\b",re.I)
SQL = """
 SELECT m.id,m.created_at,t.id AS thread,t.project_id AS project,r.id AS run,
        m.metadata->>'display_content' AS body
 FROM messages m JOIN conversations t ON t.id=m.conversation_id
 JOIN runtime_runs r ON m.metadata->>'run_id'=r.id::text AND r.thread_id=t.id::text
 WHERE NOT t.archived AND r.kind='chat' AND r.status='completed' AND m.role='user'
 AND m.metadata->>'source'='chat_api' AND m.metadata->'attachments'='[]'::jsonb
 AND NOT m.metadata ? 'memory_excluded'
 AND length(m.metadata->>'display_content') BETWEEN 5 AND 400
 AND NOT EXISTS (SELECT 1 FROM memory_card_versions v JOIN memory_cards c ON c.id=v.card_id
                 WHERE v.document->'source_runs' ? r.id::text)
"""
def scope(row):
    return "project-"+str(row["project"]) if row["project"] else "thread-"+str(row["thread"])

def safe(row):
    text = row["body"].strip()
    return eligible(text) and not SECRET.search(text) and not _CLOSING.fullmatch(text) and "?" not in text

def proposal(a,b):
    if scope(a)!=scope(b) or (a["project"] and a["thread"]==b["thread"]):
        return
    x,y=a["body"].strip(),b["body"].strip()
    if x.casefold()==y.casefold():
        return
    common=sorted((topics(x)&topics(y))-NOISE)
    if len(common)<2:
        return
    subject=", ".join(w[:32] for w in common[:3])
    if bool(NEG.search(x))!=bool(NEG.search(y)) or (_CLEAR.match(x) and _CLEAR.match(y)):
        return "Possibile revisione",f"Le due indicazioni su {subject} sono compatibili? Quale resta valida?"
    if IDEA.search(x) or IDEA.search(y):
        return "Idea da riprendere",f"Una proposta precedente su {subject} potrebbe essere utile ora? Controlla entrambe le fonti."
    if len(common)>=3 or (len(common)>=2 and len(topics(x)|topics(y))<=9):
        return "Collegamento da verificare",review_question(x,y)

def review_cards(c,previous,preview,touched,quota,batch):
    """Review only approved current decisions; never propagate their contents to other scopes."""
    if quota<=0:
        return 0,previous.get("card_cursor"),0
    from core.domain.memory_library import _VALID_NOW
    sql=f"""WITH active AS (
        SELECT c.id,c.scope,c.current_version AS version,v.document FROM memory_cards c
        JOIN memory_card_versions v ON c.id=v.card_id AND v.version=c.current_version
        WHERE v.document->>'state'='approved' AND {_VALID_NOW}
        AND (c.scope !~ '^(thread|project)-' OR EXISTS (
             SELECT 1 FROM conversations t WHERE NOT t.archived AND (
                 c.scope='thread-'||t.id OR c.scope='project-'||t.project_id)))
        AND NOT EXISTS (SELECT FROM jsonb_array_elements_text(v.document->'source_runs') src
            WHERE NOT EXISTS (SELECT FROM runtime_runs r JOIN conversations t ON r.thread_id=t.id::text
                WHERE r.id::text=src AND r.status='completed' AND NOT t.archived
                AND (c.scope='thread-'||t.id OR c.scope='project-'||t.project_id)
                AND NOT EXISTS (SELECT FROM messages m WHERE m.metadata->>'run_id'=src AND m.metadata ? 'memory_excluded')))
    ) SELECT a.* FROM active a WHERE NOT EXISTS (
        SELECT 1 FROM active b CROSS JOIN LATERAL jsonb_array_elements(b.document->'relations') e
        WHERE e->>'kind'='supersedes' AND e->>'target_id'=a.id::text)
    """
    cursor=previous.get("card_cursor")
    cards=c.execute(sql+" AND a.id> %s::uuid ORDER BY a.id LIMIT %s",
                    (cursor or "00000000-0000-0000-0000-000000000000",batch+1)).fetchall()
    proposed=0
    scanned=0
    last=None
    for a in cards[:batch]:
        last=str(a['id'])
        scanned+=1
        sid=a['scope']
        if sid in touched:
            continue
        left=a['document']
        x=left['content'].strip()
        if not eligible(x) or SECRET.search(x):
            continue
        for b in c.execute(sql+" AND a.scope=%s AND a.id<%s ORDER BY a.id DESC LIMIT 180",(sid,a['id'])).fetchall():
            right=b['document']
            y=right['content'].strip()
            if not eligible(y) or SECRET.search(y) or x.casefold()==y.casefold():
                continue
            if any(r['target_id'] in (last,str(b['id'])) for d in (left,right) for r in d.get('relations',[])):
                continue
            shared=(topics(x)&topics(y))-NOISE
            if len(shared)<3 or not (bool(NEG.search(x))!=bool(NEG.search(y)) or IDEA.search(x+' '+y)
                                    or (left['kind']==right['kind']=='decision' and left['title']==right['title'])):
                continue
            slug="auto-keeper-"+sha256((last+str(b['id'])).encode()).hexdigest()[:32]
            if c.execute("SELECT 1 FROM memory_cards WHERE scope=%s AND slug=%s",(sid,slug)).fetchone():
                continue
            if not preview:
                from core.domain.health_alerts import create
                versions=c.execute("SELECT id,current_version FROM memory_cards WHERE id=ANY(%s) ORDER BY id FOR SHARE",
                                   ([a['id'],b['id']],)).fetchall()
                if {v['id']:v['current_version'] for v in versions}!={a['id']:a['version'],b['id']:b['version']}:
                    continue
                card=_save_card(c,CardCreate(scope=sid,slug=slug,title="Due schede da confrontare",
                    description=f"Custode · versioni {a['version']} e {b['version']}",
                    content="Le due schede collegate sembrano riguardare lo stesso tema. Restano valide entrambe o va aggiornata una decisione?",
                    relations=[dict(kind='relates_to',target_id=d['id']) for d in (a,b)],
                    state="draft",assertion="inference",kind="note"))
                create(c,source="memory",kind="review",severity="info",title="Custode della memoria",
                       body=f"Confronto da verificare in Biblioteca, ambito {sid}.",url="#memory-management",ref=str(card['id']))
            touched.add(sid)
            proposed+=1
            break
        if proposed>=quota:
            return proposed,last,scanned
    return proposed,last if len(cards)>batch else None,scanned


def status():
    return json.loads(STATE.read_text()) if STATE.exists() else {}

def review(*, now=None, preview=False, batch=96):
    now=(now or datetime.now(ROME)).astimezone(ROME)
    day=now.date().isoformat()
    with db_connection() as c:
        c.execute("SET LOCAL statement_timeout='2s'")
        if not c.execute("SELECT pg_try_advisory_xact_lock(hashtext('memory-keeper-v1')) AS ok").fetchone()["ok"]:
            return {"status":"busy"}
        previous=status()
        if not preview and previous.get("day")==day:
            return {"status":"already_done"}
        cursor=previous.get("cursor")
        clause=" AND (m.created_at,m.id)>(%s::timestamptz,%s::uuid)" if cursor else ""
        rows=c.execute(SQL+clause+" ORDER BY m.created_at,m.id LIMIT %s FOR SHARE OF t,m",
                       (*cursor,batch+1) if cursor else (batch+1,)).fetchall()
        more=len(rows)>batch
        rows=rows[:batch]
        touched=set()
        count=0
        considered=0
        last=None
        scanned=0
        for a in rows:
            scanned+=1
            last=[a["created_at"].isoformat(),str(a["id"])]
            if not safe(a) or scope(a) in touched:
                continue
            considered+=1
            filt=" AND t.project_id=%s AND t.id<>%s" if a["project"] else " AND t.project_id IS NULL AND t.id=%s"
            args=[a["project"],a["thread"]] if a["project"] else [a["thread"]]
            others=c.execute(SQL+filt+" AND (m.created_at,m.id)<(%s,%s) ORDER BY m.created_at DESC,m.id DESC LIMIT 180 FOR SHARE OF t,m",
                             (*args,a["created_at"],a["id"])).fetchall()
            for b in others:
                if not safe(b):
                    continue
                suggestion=proposal(a,b)
                if not suggestion or not suggestion[1]:
                    continue
                title,body=suggestion
                sid=scope(a)
                slug="auto-keeper-"+sha256(body.casefold().encode()).hexdigest()[:32]
                if c.execute("SELECT 1 FROM memory_cards WHERE scope=%s AND slug=%s",(sid,slug)).fetchone():
                    continue
                if not preview:
                    from core.domain.health_alerts import create
                    c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))",(sid,))
                    card=_save_card(c,CardCreate(scope=sid,slug=slug,title=title,kind="note",
                        description="Custode · ipotesi da valutare su due messaggi del proprietario",
                        content=body,source_runs=[b["run"],a["run"]],state="draft",assertion="inference"))
                    create(c,source="memory",kind="review",severity="info",title="Custode della memoria",
                           body=f"Bozza da verificare in Biblioteca, ambito {sid}.",url="#memory-management",ref=str(card["id"]))
                count+=1
                touched.add(sid)
                break
            # Reserve a card review slot on alternating days, even under chat backlog.
            if count>=(1 if now.date().toordinal()%2 else 2):
                more=True
                break
        added,card_cursor,card_scanned=review_cards(c,previous,preview,touched,2-count,batch)
        result=dict(card_cursor=card_cursor,card_scanned=card_scanned,day=day,at=now.isoformat(),cursor=last if more else None,considered=considered,
                    scanned=scanned,
                    proposals=count+added,status="preview" if preview else "completed")
    if not preview:
        tmp=STATE.with_suffix("."+uuid4().hex)
        with tmp.open("x") as f:
            json.dump(result,f)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(STATE)
    return result

def tick(now=None):
    now=(now or datetime.now(ROME)).astimezone(ROME)
    if os.getenv("CORA_MEMORY_KEEPER","1")!="1" or os.getenv("CORA_HYBRID_MEMORY","1")!="1":
        return "disabled"
    if not (195<=now.hour*60+now.minute<360):
        return "outside"
    from core.runtime import runtime
    if runtime.snapshot() or not runtime.slot.acquire(blocking=False):
        return "busy"
    try:
        return review(now=now)["status"]
    finally:
        runtime.slot.release()

def loop():
    while not STOP.wait(120):
        try:
            tick()
        except Exception as exc:
            from core.infra.logging import log_event
            log_event("memory_keeper",component="memory",status="error",data={"type":type(exc).__name__})

def start():
    global THREAD
    if os.getenv("CORA_RUNTIME_MODE")!="server" or (THREAD and THREAD.is_alive()):
        return
    STOP.clear()
    THREAD=threading.Thread(target=loop,name="cora-memory-keeper",daemon=True)
    THREAD.start()

def stop():
    STOP.set()
    if THREAD:
        THREAD.join(timeout=5)
