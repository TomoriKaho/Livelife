import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { extractPageMeta } from './page-meta.mjs';

test('extractPageMeta returns the literal without touching the rest of the script', () => {
  const source = `<script>
import { helper } from './x';
const local = { ignored: true };
export const pageMeta = { key: 'demo', id: 'D-99', title: '演示 } 标题', note: "a // b" };
</script>`;
  assert.equal(extractPageMeta(source), `{ key: 'demo', id: 'D-99', title: '演示 } 标题', note: "a // b" }`);
});

test('extractPageMeta rejects pages without a literal pageMeta', () => {
  assert.throws(() => extractPageMeta('<script setup>const a = 1</script>', 'A.vue'), /未找到/);
  assert.throws(() => extractPageMeta('<script>export const pageMeta = makeMeta();</script>', 'B.vue'), /必须是对象字面量/);
  assert.throws(() => extractPageMeta('<script>export const pageMeta = { key: "x" </script>', 'C.vue'), /未闭合/);
});

test('every src/pages/*Page.vue exports a literal pageMeta with unique key and id', () => {
  const dir = new URL('../src/pages/', import.meta.url);
  const files = readdirSync(dir).filter(name => name.endsWith('Page.vue'));
  assert.ok(files.length >= 9, `only found ${files.length} page files`);
  const keys = new Set();
  const ids = new Set();
  for (const file of files) {
    const literal = extractPageMeta(readFileSync(new URL(file, dir), 'utf8'), file);
    const meta = Function(`return (${literal})`)();
    assert.ok(meta.key && meta.id, `${file} is missing key/id`);
    assert.ok(!keys.has(meta.key), `duplicate key ${meta.key}`);
    assert.ok(!ids.has(meta.id), `duplicate id ${meta.id}`);
    keys.add(meta.key);
    ids.add(meta.id);
  }
});
