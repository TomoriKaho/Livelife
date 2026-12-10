import { ActivityReadError, isTransientActivityStatus, validCalendarSummary, type CalendarSummary } from './activity-contract.ts';

type ReadPage = (offset: number, signal: AbortSignal) => Promise<unknown>;

async function readPageWithRetry(read: ReadPage, offset: number, signal: AbortSignal, timeoutMs: number) {
  for (let attempt = 0; ; attempt++) {
    if (signal.aborted) throw new DOMException('Calendar load cancelled', 'AbortError');
    const controller = new AbortController();
    const abort = () => controller.abort();
    signal.addEventListener('abort', abort, { once: true });
    const timer = setTimeout(abort, timeoutMs);
    try {
      // Enforce the deadline even when an adapter settles after cancellation.
      return await new Promise<unknown>((resolve, reject) => {
        controller.signal.addEventListener('abort', () => reject(controller.signal.reason), { once: true });
        read(offset, controller.signal).then(resolve, reject);
      });
    } catch (cause) {
      if (signal.aborted) throw cause;
      const error = controller.signal.aborted ? new ActivityReadError('timeout', '活动读取超时，请重试。') : cause;
      const transient = error instanceof ActivityReadError && (
        error.kind === 'timeout' || error.kind === 'network' || error.kind === 'response' ||
        isTransientActivityStatus(error.status)
      );
      if (attempt > 0 || !transient) throw error;
    } finally {
      clearTimeout(timer);
      signal.removeEventListener('abort', abort);
    }
  }
}

export async function loadCalendarPages(read: ReadPage, signal: AbortSignal, timeoutMs = 15_000) {
  const items = new Map<string, CalendarSummary>();
  let offset = 0;
  for (let page = 0; page < 100; page++) {
    const value = await readPageWithRetry(read, offset, signal, timeoutMs);
    if (!value || typeof value !== 'object' || !('items' in value) || !Array.isArray(value.items)
      || !value.items.every(validCalendarSummary) || !('next_offset' in value)
      || (value.next_offset !== null && (typeof value.next_offset !== 'number'
        || !Number.isInteger(value.next_offset) || value.next_offset <= offset))) {
      throw new Error('日历响应格式不正确。');
    }
    for (const item of value.items) items.set(item.information.id, item);
    if (value.next_offset === null) return [...items.values()];
    offset = value.next_offset;
  }
  throw new Error('活动数量超过查询上限，请缩小范围或联系维护者。');
}
