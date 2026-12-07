import test from 'node:test';
import assert from 'node:assert/strict';
import {
  canRetryMessage,
  failureNoticeText,
  isTransientBusyError,
  messageStatusNote,
} from '../src/pages/agent/message-state.ts';

test('only failed or cancelled assistant messages expose retry', () => {
  assert.equal(canRetryMessage({ role: 'agent', status: 'failed' }), true);
  assert.equal(canRetryMessage({ role: 'assistant', status: 'cancelled' }), true);
  assert.equal(canRetryMessage({ role: 'agent', status: 'completed' }), false);
  assert.equal(canRetryMessage({ role: 'agent', status: 'pending' }), false);
  assert.equal(canRetryMessage({ role: 'user', status: 'failed' }), false);
});

test('marks partial EOF, length truncation and cancellation clearly without mislabeling completed replies', () => {
  assert.equal(messageStatusNote({ role: 'agent', status: 'completed', text: '完整回答' }), '');
  assert.equal(messageStatusNote({ role: 'agent', status: 'pending', text: '流式片段' }), '');
  assert.match(
    messageStatusNote({ role: 'agent', status: 'failed', text: '半截文本', errorCode: 'model_incomplete_stream' }),
    /未完整生成/,
  );
  assert.match(
    messageStatusNote({ role: 'agent', status: 'failed', text: '截断文本', errorCode: 'model_length_limit' }),
    /长度上限.*未完整生成/,
  );
  assert.match(
    messageStatusNote({ role: 'agent', status: 'cancelled', text: '中途停下' }),
    /已中断.*未完整生成/,
  );
  assert.match(
    messageStatusNote({ role: 'agent', status: 'failed', text: '', errorCode: 'model_timeout' }),
    /超时/,
  );
});

test('identifies in-progress conflicts and maps failure notices', () => {
  assert.equal(isTransientBusyError('request_in_progress'), true);
  assert.equal(isTransientBusyError('user_request_in_progress'), true);
  assert.equal(isTransientBusyError('model_timeout'), false);
  assert.match(failureNoticeText('token_quota_exceeded'), /剩余额度不足/);
  assert.match(failureNoticeText('request_in_progress'), /仍在生成中/);
  assert.match(failureNoticeText('model_length_limit'), /长度上限/);
});

test('failed message keeps the local reset time visible and older servers have a retry hint', () => {
  const resetAt = '2027-01-01T00:00:00+00:00';
  const local = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(resetAt));
  for (const [errorCode, label] of [['token_quota_exceeded', '剩余额度不足'], ['user_rate_limited', '本分钟'], ['ip_rate_limited', '每小时']]) {
    const message = { role: 'agent', status: 'failed', errorCode };
    const hint = messageStatusNote({ ...message, resetAt });
    assert.ok(hint.includes(label) && hint.includes(local) && hint.includes('重试'));
    const fallback = messageStatusNote(message);
    assert.ok(fallback.includes(label) && fallback.includes('重试') && !fallback.includes('本地时间'));
  }
  assert.doesNotMatch(failureNoticeText('user_request_in_progress', resetAt), /重置/);
});
