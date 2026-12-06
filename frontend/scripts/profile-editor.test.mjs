import test from 'node:test';
import assert from 'node:assert/strict';
import { createProfileEditor } from '../src/state/profile-editor.ts';

const initial = { nickname: '预览', bio: '', avatar: 'student' };
const profile = { display_name: '账号甲', bio: '简介', interests: [], avatar_id: 'leaf' };
const ok = data => ({ ok: true, data });
const deferred = () => { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; };
function fixture(overrides = {}) {
  let identity = 'a';
  const driver = { read: async () => ok(profile), write: async patch => ok({ ...profile, ...patch }), ...overrides };
  const editor = createProfileEditor(driver, () => identity, initial);
  return { editor, change() { identity = 'b'; editor.reset(); } };
}
test('read restores avatar, cancel discards draft, confirmed save includes all editable fields', async () => {
  const patches = [];
  const { editor } = fixture({ write: async patch => { patches.push(patch); return ok({ ...profile, ...patch }); } });
  await editor.load(); assert.equal(editor.state.profile.avatar, 'leaf');
  editor.begin(); editor.state.draft.avatar = 'star'; editor.cancel();
  assert.equal(editor.state.draft.avatar, 'leaf'); assert.equal(patches.length, 0);
  editor.begin(); Object.assign(editor.state.draft, { avatar: 'star', nickname: ' 新昵称 ', bio: ' 新简介 ' });
  assert.equal(await editor.save(), true);
  assert.deepEqual(patches, [{ avatar_id: 'star', display_name: '新昵称', bio: '新简介' }]);
  assert.equal(editor.state.profile.avatar, 'star');
});
test('failed save preserves draft and does not claim success; repeated clicks share one pending write', async () => {
  const gate = deferred(); let calls = 0;
  const { editor } = fixture({ write: () => { calls++; return gate.promise; } });
  await editor.load(); editor.begin(); editor.state.draft.avatar = 'star';
  const pending = editor.save(); assert.equal(await editor.save(), false); assert.equal(calls, 1);
  assert.equal(editor.state.profile.avatar, 'leaf');
  gate.resolve({ ok: false, error: 'offline' }); assert.equal(await pending, false);
  assert.equal(editor.state.profile.avatar, 'leaf'); assert.equal(editor.state.draft.avatar, 'star');
  assert.equal(editor.state.saveError, 'offline'); assert.equal(editor.state.saving, false);
});
test('account change discards delayed reads, saves, errors and cleanup', async () => {
  for (const operation of ['read', 'save']) {
    const gate = deferred(); const f = fixture(operation === 'read' ? { read: () => gate.promise } : { write: () => gate.promise });
    let pending;
    if (operation === 'read') pending = f.editor.load();
    else { await f.editor.load(); f.editor.begin(); f.editor.state.draft.avatar = 'star'; pending = f.editor.save(); }
    f.change(); gate.resolve(ok(profile)); await pending;
    assert.deepEqual(f.editor.state.profile, initial); assert.deepEqual(f.editor.state.draft, initial);
    assert.equal(f.editor.state.loaded, false); assert.equal(f.editor.state.saving, false);
    assert.equal(f.editor.state.error, ''); assert.equal(f.editor.state.saveError, '');
  }
});
test('unknown stored avatars use default; an old backend ignoring the avatar cannot confirm success', async () => {
  const { editor } = fixture({ read: async () => ok({ ...profile, avatar_id: 'unknown' }), write: async () => ok({ ...profile, avatar_id: undefined }) });
  await editor.load(); assert.equal(editor.state.profile.avatar, 'student');
  editor.begin(); editor.state.draft.avatar = 'star'; assert.equal(await editor.save(), false);
  assert.equal(editor.state.profile.avatar, 'student'); assert.match(editor.state.saveError, /未确认头像/);
});
test('new reads win over older reads; leaving a form rejects a pending save acknowledgement', async () => {
  const a = deferred(), b = deferred(); let calls = 0;
  const { editor } = fixture({ read: () => ++calls === 1 ? a.promise : b.promise, write: () => a.promise });
  const old = editor.load(), fresh = editor.load(); b.resolve(ok(profile)); await fresh;
  a.resolve(ok({ ...profile, avatar_id: 'star' })); await old;
  assert.equal(editor.state.profile.avatar, 'leaf');
  const gate = deferred(); const f = fixture({ write: () => gate.promise });
  await f.editor.load(); f.editor.begin(); f.editor.state.draft.avatar = 'star';
  const pending = f.editor.save(); f.editor.cancel(); gate.resolve(ok({ ...profile, avatar_id: 'star' }));
  assert.equal(await pending, false); assert.equal(f.editor.state.profile.avatar, 'leaf');
});

test('failed reread locks editing until a fresh result, and a save applies confirmed interests', async () => {
  let reads = 0;
  const { editor } = fixture({
    read: async () => ++reads === 2 ? { ok: false, error: 'offline' } : ok(profile),
    write: async patch => ok({ ...profile, ...patch, interests: ['music'] }),
  });
  await editor.load(); await editor.load();
  assert.equal(editor.state.loaded, false); assert.equal(await editor.save(), false);
  assert.equal(editor.state.profile.avatar, 'leaf');
  await editor.load(); editor.begin(); assert.equal(await editor.save(), true);
  assert.deepEqual(editor.state.interests, ['music']);
});
