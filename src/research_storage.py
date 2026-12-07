"""Bounded HTTP reads and streaming archive serialization."""
import gc,gzip,io,json,os
import ijson
from array import array
from tempfile import TemporaryFile
from itertools import islice


def release_cycle_memory():
 gc.collect()
 # A long-lived Linux worker can retain freed pages in libc's heap.
 if os.name=="posix":
  import ctypes
  trim=getattr(ctypes.CDLL(None),"malloc_trim",None)
  if trim:trim(0)

def _json_default(value):
    if isinstance(value,array):return value.tolist()
    raise TypeError(f'unsupported archive value: {type(value).__name__}')

def encode_state(data):
    output=io.BytesIO()
    _encode_archive(data, output)
    return output.getvalue()


def _encode_archive(data, output):
    with gzip.GzipFile(fileobj=output,mode='wb',compresslevel=3,mtime=0) as zipped:
        with io.TextIOWrapper(zipped,encoding='utf-8') as text:
            json.dump(data,text,separators=(',',':'),ensure_ascii=False,allow_nan=False,default=_json_default)
def decode_state(payload, *, skip_review=False, for_cycle=False):
    return _decode_archive(io.BytesIO(payload), skip_review=skip_review, for_cycle=for_cycle)


def _decode_archive(source, *, skip_review, for_cycle=False):
    # Share repeated JSON field names inside this decode. The table is local
    # and capped so growing archive identifiers cannot accumulate across cycles.
    field_names = {}
    values = {}
    shared_metadata = {}

    class ArchiveMap(dict):
        __slots__ = ()

        def __setitem__(self, key, value):
            if key in field_names or ("|" not in key and len(key) <= 48 and len(field_names) < 512):
                key = field_names.setdefault(key, key)
            if key in ("pair", "frame", "model_version", "method", "validation_at_issue",
                       "model_origin", "reference_at_utc", "due_at_utc", "target_at_utc",
                       "measured_at_utc", "checked_at_utc", "updated_at_utc", "evidence_source", "reason", "status") and isinstance(value, str):
                if value in values or len(values) < 32768:
                    value = values.setdefault(value, value)
            super().__setitem__(key, value)

    def archive_events(zipped):
        events = iter(ijson.parse(zipped, use_float=True))
        omitted = {"autonomous_review"} if skip_review else set()
        if for_cycle:
            # Reconciliation rebuilds these projections from the immutable journal.
            omitted.update(("approvals","learning","feedback","validation","measurement_summary"))
        if omitted:
            events = (item for item in events
                      if item[0].split(".", 1)[0] not in omitted
                      and not (item[0] == "" and item[1] == "map_key" and item[2] in omitted))
        for prefix, event, value in events:
            if skip_review and event == "start_map" and prefix in (
                "records.item.features.news", "records.item.news_effect",
                "records.item.features.neural_model"
            ):
                builder = ijson.common.ObjectBuilder(map_type=ArchiveMap)
                builder.event(event, value)
                depth = 1
                for _, item, detail in events:
                    builder.event(item, detail)
                    depth += (item in ("start_map", "start_array")) - (item in ("end_map", "end_array"))
                    if depth == 0:
                        break
                value = builder.value
                # These saved observations are read-only during reconciliation.
                # Reusing identical values avoids allocating one metadata object tree per forecast.
                key = json.dumps(value, sort_keys=True, separators=(",", ":"))
                if key in shared_metadata:
                    value = shared_metadata[key]
                elif len(shared_metadata) < 8192 and len(key) < (8192 if prefix.endswith(".neural_model") else 1024):
                    shared_metadata[key] = value
                yield prefix, "number", value
            elif prefix == "records.item.features.recent_returns" and event == "start_array":
                returns = array("d")
                nested = 0
                for _, item, number in events:
                    if item == "end_array" and nested == 0:
                        break
                    if item in ("start_map", "start_array"):
                        nested += 1
                    elif item in ("end_map", "end_array"):
                        nested -= 1
                    elif item == "number" and nested == 0:
                        returns.append(number)
                yield prefix, "number", returns
            else:
                yield prefix, event, value

    with gzip.GzipFile(fileobj=source,mode="rb") as zipped:
        data = next(ijson.items(archive_events(zipped), "", map_type=ArchiveMap))
    if not isinstance(data,dict):raise ValueError('invalid_research_state')
    return data

ARCHIVE_CHUNK_SIZE = 256 * 1024


def prepare_archive_chunks(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS research_state_chunks (
            position INTEGER PRIMARY KEY, revision TIMESTAMPTZ NOT NULL,
            payload BYTEA NOT NULL
        )
    """)


def read_archive(conn, revision, *, for_cycle=False):
    with TemporaryFile() as payload:
        with conn.cursor(name="stamp_archive_read") as cursor:
            cursor.itersize = 8
            cursor.execute("""
                SELECT payload FROM research_state_chunks
                WHERE revision=%s ORDER BY position
            """, (revision,))
            for row in cursor:
                payload.write(row[0])
        if payload.tell():
            payload.seek(0)
            return _decode_archive(payload, skip_review=True, for_cycle=for_cycle)
    # The original snapshot remains readable until the first chunked commit.
    row = conn.execute("SELECT payload FROM research_state_compact WHERE id=1").fetchone()
    return decode_state(row[0], skip_review=True, for_cycle=for_cycle)


def write_batches(cursor, sql, rows, size=8):
    """Bound the amount of encoded archive data submitted to libpq at once."""
    rows = iter(rows)
    while batch := list(islice(rows, size)):
        cursor.executemany(sql, batch)


def write_archive(conn, data):
    revision = conn.execute("""
        UPDATE research_state_compact SET updated_at=clock_timestamp()
        WHERE id=1 RETURNING updated_at
    """).fetchone()[0]
    with TemporaryFile() as payload, conn.cursor() as cursor:
        _encode_archive(data, payload)
        payload.seek(0)
        chunks = iter(lambda: payload.read(ARCHIVE_CHUNK_SIZE), b"")
        write_batches(cursor, """
            INSERT INTO research_state_chunks(position,revision,payload) VALUES (%s,%s,%b)
            ON CONFLICT (position) DO UPDATE
            SET revision=EXCLUDED.revision,payload=EXCLUDED.payload
        """, ((position, revision, chunk) for position, chunk in enumerate(chunks)))
    conn.execute("DELETE FROM research_state_chunks WHERE revision<>%s", (revision,))


PAIR_MAPS=('approvals','learning','feedback','validation','measurement_summary','model_selections','forecast_adaptation','peer_model_overrides')
def pair_states(data, *, review=None):
    groups={}
    for row in data.get('records') or []:
        pair=row.get('pair')
        if pair:groups.setdefault(pair,[]).append(row)
    decisions=(data.get('autonomous_review') or {}).get('decisions') or {}
    pair_maps={key:{} for key in PAIR_MAPS}
    for key, by_pair in pair_maps.items():
        for identity,value in (data.get(key) or {}).items():
            pair,separator,_=identity.partition('|')
            if separator and pair in groups:
                by_pair.setdefault(pair,{})[identity]=value
    retries=set(data.get('retry_pairs') or [])
    cycle=data.get('cycle_result') or {}
    processed=set(cycle.get('processed') or [])
    failed=cycle.get('failed') or {}
    total=len(data.get('records') or [])
    for pair,records in groups.items():
        state={key:data.get(key) for key in ('universe','loop_updated_at_utc','checked_at_utc','model_selection_diagnostics','settlement','peer_models')}
        state.update(records=records,archive_records_total=total,retry_pairs=[pair] if pair in retries else [])
        state['cycle_result']={'at_utc':cycle.get('at_utc'),'processed':[pair] if pair in processed else [],
                               'failed':{pair:failed[pair]} if pair in failed else {}}
        for key,by_pair in pair_maps.items():state[key]=by_pair.get(pair,{})
        state['autonomous_review']={key:(data.get('autonomous_review') or {}).get(key) for key in ('checked_at_utc','policy')}
        if review is None:
            pair_decisions={r['id']:decisions[r['id']] for r in records if r.get('id') in decisions}
        else:
            pair_decisions={r['id']:review(r) for r in records if r.get('id')}
            for decision in pair_decisions.values():
                data['autonomous_review']['counts'][decision['status']]+=1
        state['autonomous_review']['decisions']=pair_decisions
        evidence=data.get('venue_evidence') or {}
        state['venue_evidence']={'retrieved_at_utc':evidence.get('retrieved_at_utc'),'pairs':{pair:evidence.get('pairs',{}).get(pair,{})}}
        yield pair,state

def publish_pair_states(conn,data, *, review=None):
    conn.execute('CREATE TABLE IF NOT EXISTS research_pair_state (pair TEXT PRIMARY KEY, payload BYTEA NOT NULL, updated_at TIMESTAMPTZ DEFAULT NOW())')
    conn.execute("INSERT INTO research_pair_state(pair,payload) VALUES ('__peer_models__',%b) ON CONFLICT (pair) DO UPDATE SET payload=EXCLUDED.payload,updated_at=NOW()", (encode_state({'records':[], 'peer_models':data.get('peer_models',{}), 'loop_updated_at_utc':data.get('loop_updated_at_utc')}),))
    conn.execute("INSERT INTO research_pair_state(pair,payload) VALUES ('__market_news__',%b) ON CONFLICT (pair) DO UPDATE SET payload=EXCLUDED.payload,updated_at=NOW()", (encode_state({'records':[], 'news_intelligence':data.get('news_intelligence',{}), 'loop_updated_at_utc':data.get('loop_updated_at_utc')}),))
    with conn.cursor() as cursor:
        write_batches(cursor, 'INSERT INTO research_pair_state (pair,payload) VALUES (%s,%b) ON CONFLICT (pair) DO UPDATE SET payload=EXCLUDED.payload,updated_at=NOW()',((pair,encode_state(state)) for pair,state in pair_states(data,review=review)))

def load_pair(pair):
    import os
    if not os.getenv('DATABASE_URL'):
        from multi_asset_governor import load
        return next((state for key,state in pair_states(load()) if key==pair),{'records':[]})
    import psycopg
    with psycopg.connect(os.environ['DATABASE_URL'],connect_timeout=5) as conn:
        exists=conn.execute("SELECT to_regclass('public.research_pair_state')").fetchone()[0]
        if not exists:raise RuntimeError('pair_index_initializing')
        row=conn.execute("""
            SELECT payload FROM research_pair_state
            WHERE pair=%s OR pair='__peer_models__'
            ORDER BY (pair=%s) DESC LIMIT 1
        """,(pair,pair)).fetchone()
        return decode_state(row[0]) if row else {'records':[]}
