import test from 'node:test';
import assert from 'node:assert/strict';
import { accountPane, accountPanes, safeReturnTo } from '../src/api/auth-return.ts';
test('login destinations and panel restoration share one whitelist', () => {
  assert.equal(safeReturnTo('/more'), '/more');
  for (const pane of accountPanes) {
    assert.equal(accountPane(pane), pane);
    assert.equal(safeReturnTo(`/more?pane=${pane}`), `/more?pane=${pane}`);
  }
  for (const bad of [null, [], 'home', 'account', 'PROFILE']) assert.equal(accountPane(bad), null);
});
test('return targets reject arbitrary paths, ambiguous parameters and encoded attacks', () => {
  for (const bad of ['https://evil.test', '//evil.test', '/more#profile', '/more?pane=account', '/more?pane=profile&pane=favorites', '/more?pane=profile&next=x', '/more/../agent', '/more?pane=%0aprofile', '/more\\evil', ' /more', '/MORE', '/more?pane=profile#x']) {
    assert.equal(safeReturnTo(bad), null, bad);
  }
});
