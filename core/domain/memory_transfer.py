"""CORA memory JSONL. Trusted owner CLI only, always wrap the stream with age.
Import only on an empty offline instance of the same schema. Never run SQL from input.
"""
import base64
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from uuid import UUID

from core.domain.chat_attachments import attachment_root
from core.infra.database import close_pool, db_connection

TABLES = """system_context system_context_versions conversation_projects conversations
runtime_runs messages conversation_summaries episodes memories memory_versions memory_sources
memory_relations memory_cards memory_card_versions memory_card_search automation_memory_reviews
working_memory chat_attachments chat_consultations visible_model_output domain_event_clock
domain_events action_approvals capability_operations""".split()
SEEDS = {'system_context','system_context_versions','domain_event_clock'}
FORMAT = 'cora-memory-v1'

def check(ok,why):
    if not ok:
        raise ValueError(why)

def header(c):
    return {'format':FORMAT,'tables':TABLES,'migrations':c.execute(
        'SELECT version,checksum FROM cora_schema_migrations ORDER BY version').fetchall()}

def attachment(base,row):
    rel=Path(row['storage_path'])
    check(len(rel.parts)==2 and rel.parts[0]==UUID(str(row['id'])).hex and rel.name not in ('.','..')
          and not rel.is_absolute() and '\\' not in rel.name,'unsafe attachment')
    p=base / rel
    check(p.resolve()==p and not p.is_symlink() and not p.parent.is_symlink(),'attachment symlink')
    return p

def serialize(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(',',':')).encode()+b'\n'

def export(out):
    root=attachment_root()
    h=hashlib.sha256()
    counts={}
    def emit(line):
        h.update(line)
        out.write(line)
    with db_connection() as c:
        c.commit()
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        c.execute("SET LOCAL TIME ZONE 'UTC'")
        check(not c.execute("SELECT 1 FROM runtime_runs WHERE status IN ('queued','running','cancelling') LIMIT 1").fetchone(),'busy')
        emit(serialize(header(c)))
        for table in TABLES:
            counts[table]=0
            with c.cursor(name='memory_export') as rows:
                rows.execute(f'SELECT row_to_json(t)::text AS doc FROM public.{table} t')
                for row in rows:
                    b=row['doc'].encode()
                    if table=='chat_attachments':
                        d=json.loads(b)
                        p=attachment(root,d)
                        check(p.is_file() and p.stat().st_size==d['size_bytes']<=5000000,'attachment missing')
                        data=p.read_bytes()
                        check(hashlib.sha256(data).hexdigest()==d['sha256'],'attachment mismatch')
                        b=b+ b',"'+base64.b64encode(data)+b'"'
                    emit(b'["'+table.encode()+b'",'+b+b']\n')
                    counts[table]+=1
    out.write(serialize({'counts':counts,'sha256':h.hexdigest()}))
    out.flush()
    return counts

def restore(inp):
    root=attachment_root()
    check(not any(root.iterdir()),'attachment directory must be empty')
    h=hashlib.sha256()
    counts=dict.fromkeys(TABLES,0)
    moved=[]
    with tempfile.TemporaryDirectory(dir=root) as temp:
        stage=Path(temp)
        try:
            with db_connection() as c:
                c.execute("SET LOCAL TIME ZONE 'UTC'")
                c.execute("SET LOCAL lock_timeout='3s'")
                c.execute("LOCK TABLE "+','.join('public.'+t for t in TABLES)+" IN ACCESS EXCLUSIVE MODE")
                for t in TABLES:
                    if t not in SEEDS:
                        check(not c.execute(f'SELECT 1 FROM public.{t} LIMIT 1').fetchone(),'destination in use')
                for t in ('system_context','system_context_versions'):
                    check(not c.execute(f"SELECT 1 FROM {t} WHERE version<>1 OR content<>'' OR metadata<>'{{}}'::jsonb").fetchone(),'profile in use')
                check(not c.execute('SELECT 1 FROM domain_event_clock WHERE sequence<>0').fetchone(),'event clock in use')
                line=inp.readline()
                check(json.loads(line)==header(c),'schema mismatch')
                h.update(line)
                c.execute("CREATE TEMP TABLE transfer_rows (bucket text, doc jsonb) ON COMMIT DROP")
                trailer=None
                with c.cursor().copy('COPY transfer_rows(bucket,doc) FROM STDIN') as cp:
                    for line in inp:
                        if line.startswith(b'{'):
                            trailer=json.loads(line)
                            break
                        h.update(line)
                        entry=json.loads(line)
                        name,d=entry[:2]
                        check(name in counts and isinstance(d,dict),'unexpected record')
                        counts[name]+=1
                        if name=='chat_attachments':
                            path=attachment(stage,d)
                            data=base64.b64decode(entry[2],validate=True)
                            check(len(data)==d['size_bytes']<=5000000 and hashlib.sha256(data).hexdigest()==d['sha256'],'attachment mismatch')
                            path.parent.mkdir()
                            with path.open('xb') as f:
                                f.write(data)
                        raw=line.split(b',',1)[1].rstrip()[:-1]
                        if name=='chat_attachments':
                            raw=raw.rsplit(b',"',1)[0]
                        cp.write_row((name,raw.decode()))
                check(trailer==dict(counts=counts,sha256=h.hexdigest()) and not inp.read(1),'incomplete stream')
                check(counts['system_context']==counts['domain_event_clock']==1,'missing baseline')
                for t in SEEDS:
                    c.execute(f'DELETE FROM public.{t}')
                for t in TABLES:
                    c.execute(f"""INSERT INTO public.{t} SELECT (jsonb_populate_record(NULL::public.{t},doc)).*
                                FROM transfer_rows WHERE bucket=%s""",(t,))
                    check(c.execute(f'SELECT count(*) AS n FROM public.{t}').fetchone()['n']==counts[t],'row mismatch')
                    # Verify roundtrip values before any destination-specific adaptations.
                    diff=c.execute(f"""SELECT 1 FROM (
                        SELECT doc FROM transfer_rows WHERE bucket=%s
                        EXCEPT ALL SELECT to_jsonb(x) FROM public.{t} x) d LIMIT 1""",(t,)).fetchone()
                    check(not diff,'content mismatch '+t)
                c.execute('SET CONSTRAINTS ALL IMMEDIATE')
                c.execute("UPDATE conversations SET transcript_path=NULL")
                c.execute("""UPDATE action_approvals SET status='expired',expires_at=now(),resolved_at=now(),
                             resolved_by='memory-transfer' WHERE status IN ('pending','executing')""")
                c.execute("""UPDATE capability_operations SET status='failed',finished_at=now(),error_type='TransferInactive'
                             WHERE status IN ('pending','started')""")
                c.execute("SELECT setval(pg_get_serial_sequence('chat_consultations','id'),coalesce(max(id),1),count(*)>0) FROM chat_consultations")
                check(not c.execute("SELECT 1 FROM runtime_runs WHERE status IN ('queued','running','cancelling') LIMIT 1").fetchone(),'unfinished run')
                for folder in stage.iterdir():
                    dest=root/folder.name
                    check(not dest.exists() and not dest.is_symlink(),'attachment collision')
                    folder.rename(dest)
                    moved.append(dest)
                c.commit()
        except BaseException:
            for dest in moved:
                dest.rename(stage/dest.name)
            raise
    return counts

if __name__=='__main__':
    try:
        if sys.argv[1:]==['export'] and not sys.stdout.isatty():
            report=export(sys.stdout.buffer)
        elif sys.argv[1:]==['restore-empty'] and os.getenv('CORA_OFFLINE_RESTORE')=='1':
            report=restore(sys.stdin.buffer)
        else:
            raise ValueError('use export or offline restore-empty')
        print(json.dumps(report),file=sys.stderr)
    except Exception as exc:
        print('Transfer stopped:',type(exc).__name__,str(exc)[:70] if type(exc) is ValueError else '',file=sys.stderr)
        sys.exit(1)
    finally:
        close_pool()
