import { ActivityReadError, isActivityId, type ActivityDetail, type ActivityErrorKind } from '../../api/activity-contract.ts';

export interface DetailState { detail: ActivityDetail | null; loading: boolean; error: string; errorKind: ActivityErrorKind | null }
export const emptyDetailState = (): DetailState => ({ detail: null, loading: false, error: '', errorKind: null });
export function createDetailLoader(
  read: (id: string, signal: AbortSignal) => Promise<ActivityDetail>,
  update: (state: DetailState) => void,
  timeoutMs = 15000,
) {
  let generation = 0, controller: AbortController | null = null;
  async function reload(id: unknown) {
    const current = ++generation;
    controller?.abort();
    const active = new AbortController(); controller = active;
    if (!isActivityId(id)) {
      update({ ...emptyDetailState(), error: '请使用包含有效活动编号的链接。', errorKind: 'invalid-link' });
      return;
    }
    update({ ...emptyDetailState(), loading: true });
    let abort: () => void = () => {};
    const cancelled = new Promise<never>((_, reject) => {
      abort = () => reject(new ActivityReadError('timeout', '活动读取超时，请重试。'));
      active.signal.addEventListener('abort', abort, { once: true });
    });
    const timer = setTimeout(() => active.abort(), timeoutMs);
    try {
      const detail = await Promise.race([read(id, active.signal), cancelled]);
      if (current === generation) update({ ...emptyDetailState(), detail });
    } catch (cause) {
      if (current !== generation) return;
      update({ ...emptyDetailState(), errorKind: active.signal.aborted ? 'timeout' : cause instanceof ActivityReadError ? cause.kind : 'service',
        error: active.signal.aborted ? '活动读取超时，请重试。' : cause instanceof Error ? cause.message : '活动读取失败，请重试。' });
    } finally {
      clearTimeout(timer); active.signal.removeEventListener('abort', abort);
    }
  }
  return { reload, dispose() { generation++; controller?.abort(); } };
}
