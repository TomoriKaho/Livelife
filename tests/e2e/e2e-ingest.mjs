// Maintainer ingestion chain (use case 19): real CLI -> real PostgreSQL -> real backend API read-back.
// Drives backend/.venv python -m app.services.ingestion.official_events --import-records ... --write
// against DATABASE_URL, then checks the item through the running real backend.
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, '../..');
const OUT_DIR = process.env.E2E_OUT_DIR ? path.resolve(process.env.E2E_OUT_DIR) : path.join(HERE, '.out');
fs.mkdirSync(OUT_DIR, { recursive: true });
const PY = process.env.E2E_PYTHON ?? path.join(REPO, 'backend/.venv/Scripts/python.exe');
const API = process.env.E2E_API ?? 'http://127.0.0.1:8000';
const OUT = process.env.E2E_OUT ?? path.join(OUT_DIR, 'e2e-ingest-results.json');
const RECORDS = process.env.E2E_INGEST_RECORDS ?? path.join(OUT_DIR, 'ingest-records.json');
const DB_URL = process.env.DATABASE_URL ?? 'postgresql+psycopg://postgres:@127.0.0.1:10390/livelife';
const TITLE = 'E2E-INGEST 图书馆新书导读讲座';
const SOURCE_ID = 'e2e-official-2026-12-16';

const payload = { ranAt: new Date().toISOString(), api: API, ok: false, error: null, ms: null, results: [] };
const started = Date.now();

function check(condition, message) {
  if (!condition) throw new Error(message);
  payload.results.push(message);
}

function importRecords() {
  const out = execFileSync(
    PY,
    ['-m', 'app.services.ingestion.official_events', '--import-records', RECORDS, '--write'],
    { cwd: path.join(REPO, 'backend'), env: { ...process.env, DATABASE_URL: DB_URL }, encoding: 'utf8' },
  );
  return out.trim();
}

async function calendar(date) {
  const start = date;
  const end = new Date(Date.parse(date + 'T00:00:00Z') + 86400000).toISOString().slice(0, 10);
  const response = await fetch(`${API}/content/calendar?start=${start}&end=${end}&limit=10`);
  if (response.status !== 200) throw new Error('calendar status ' + response.status);
  const body = await response.json();
  return (body.items || []).map(item => item.information);
}

async function cleanup() {
  const script = `
from sqlalchemy import select, delete, text, inspect
from app.db.session import Database
from app.db.models import InformationRecord
d = Database.from_environment()
with d.session_factory.begin() as s:
    row = s.scalar(select(InformationRecord).where(InformationRecord.source_id=='${SOURCE_ID}', InformationRecord.platform=='library'))
    if row:
        insp = inspect(s.get_bind())
        for table in insp.get_table_names():
            for fk in insp.get_foreign_keys(table):
                if fk.get('referred_table') == 'information_records':
                    col = fk['constrained_columns'][0]
                    s.execute(text(f'DELETE FROM "{table}" WHERE "{col}" = :iid'), {'iid': row.id})
        s.delete(row)
`;
  execFileSync(PY, ['-c', script], { cwd: path.join(REPO, 'backend'), env: { ...process.env, DATABASE_URL: DB_URL } });
}

try {
  // compute a future Beijing date (+3 days) so the entry falls inside the product's calendar window
  const now = new Date();
  const beijing = new Date(now.getTime() + 8 * 3600 * 1000 + 3 * 86400 * 1000);
  const day = beijing.toISOString().slice(0, 10);
  const toIso = (offsetHours) => new Date(Date.parse(day + 'T00:00:00+08:00') + offsetHours * 3600 * 1000).toISOString();
  const record = {
    platform: 'library',
    source_id: SOURCE_ID,
    source_url: 'https://lib.pku.edu.cn/hdrl/e2e-ingest-test.htm',
    source_name: '北京大学图书馆',
    title: TITLE,
    content: 'E2E-INGEST 图书馆新书导读讲座将于本周举行，欢迎同学参加。地点：北京大学图书馆北配楼科学报告厅。',
    fetched_at: now.toISOString(),
    published_at: new Date(now.getTime() - 86400000).toISOString(),
    activity_location: '北京大学图书馆北配楼科学报告厅',
    activity_start_at: toIso(14),
    activity_end_at: toIso(16),
    raw_payload: {},
  };
  fs.writeFileSync(RECORDS, JSON.stringify([record], null, 2), 'utf8');
  const before = await calendar(day);

  // 01 — real CLI import into the real PostgreSQL database
  const first = importRecords();
  check(/Imported 1 events from 1 publishers/.test(first), '01 real CLI --import-records --write exited 0: ' + first.slice(0, 80));
  const after = await calendar(day);
  const created = after.find(item => item.title === TITLE);
  check(created && after.length === before.length + 1, '02 real GET /content/calendar on ' + day + ' returned the imported activity (count ' + before.length + ' -> ' + after.length + ')');
  check(created.activity_location === '北京大学图书馆北配楼科学报告厅', '03 calendar kept the full venue text: ' + created.activity_location);
  check(created.place && created.place.name === '北京大学图书馆', '04 LocationResolver matched the venue to place ' + JSON.stringify(created.place && created.place.name));
  check(Date.parse(created.activity_start_at) === Date.parse(record.activity_start_at), '05 activity_start_at persisted as ' + created.activity_start_at);

  // 02 — real detail endpoint serves the item
  const detailResponse = await fetch(`${API}/content/activities/${created.id}`);
  check(detailResponse.status === 200, '06 real GET /content/activities/{id} returned ' + detailResponse.status);
  const detail = await detailResponse.json();
  const info = detail.information || detail;
  check(info.title === TITLE && info.source_url === record.source_url, '07 detail endpoint returned the title and source_url from the stored record');

  // 03 — re-running the CLI is idempotent
  const second = importRecords();
  check(/Imported 1 events from 1 publishers/.test(second), '08 second real CLI import ran cleanly');
  const again = await calendar(day);
  check(again.length === after.length && again.filter(item => item.title === TITLE).length === 1 && again.find(item => item.title === TITLE).id === created.id,
    '09 re-import was idempotent: same id ' + created.id.slice(0, 8) + '…, no duplicate row');

  payload.ok = true;
} catch (error) {
  payload.error = String(error && error.message ? error.message : error);
} finally {
  try { await cleanup(); } catch (cleanupError) { payload.results.push('note: cleanup failed: ' + cleanupError.message); }
  payload.ms = Date.now() - started;
  fs.writeFileSync(OUT, JSON.stringify(payload, null, 2), 'utf8');
  for (const line of payload.results) console.log('PASS ' + line);
  if (!payload.ok) console.log('FAIL ' + payload.error);
  console.log('ms ' + payload.ms + '  written: ' + OUT);
  process.exit(payload.ok ? 0 : 1);
}
