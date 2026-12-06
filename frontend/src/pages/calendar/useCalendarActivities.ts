import { computed, onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue';

import { fetchCalendar, activityLocationLabel, type ActivityDetail } from '../../api/activities';
import { occursOn, clockOf, timeLabel, dayOf, nextDayCheck, weekPlacement } from './time';
import { onNativeResume } from '../../platform/android-navigation';

const styles = [
  { pencil: 'pink', icon: 'speaker' }, { pencil: 'mint', icon: 'music' }, { pencil: 'lavender', icon: 'people' },
];
export function calendarEvent(detail: ActivityDetail) {
  const item = detail.information;
  return { ...item, start: item.activity_start_at ? clockOf(item.activity_start_at) : null,
    end: item.activity_end_at ? clockOf(item.activity_end_at) : null,
    place: activityLocationLabel(detail),
    timeLabel: timeLabel(item), chip: item.title || '未提供标题', category: item.platform };
}
type Event = ReturnType<typeof calendarEvent>;
export function useCalendarActivities(start: Ref<string>, end: Ref<string>, undated: Ref<boolean>, today: Ref<string>) {
  const events = ref<Event[]>([]), loading = ref(false), error = ref('');
  const hasSnapshot = ref(false);
  let controller: AbortController | null = null, generation = 0;
  const publishers = computed(() => [...new Map(events.value.map(e => [e.platform, e.source_name || e.platform])).entries()]
    .sort(([a], [b]) => a.localeCompare(b)).map(([id, label], i) => ({ id, label: label.replace(/^北京大学/, ''), ...styles[i % styles.length] })));
  const filters = computed(() => [{ id: 'all', label: '全部', pencil: 'yellow', icon: 'people' }, ...publishers.value]);
  const categoryOf = (event: Event) => publishers.value.find(p => p.id === event.platform) || filters.value[0];
  const eventsOn = (key: string, category = 'all') => events.value.filter(e => (undated.value || occursOn(e, key)) && (category === 'all' || e.platform === category));
  const marksOn = (key: string, category = 'all') => [...new Map(eventsOn(key, category).map(e => [e.platform, categoryOf(e)])).values()];
  const chipAt = (key: string, hour: number, category = 'all') => eventsOn(key, category).filter(e => weekPlacement(e, key) === 'timed' && e.start && e.activity_start_at && dayOf(e.activity_start_at) === key && hour === Math.floor(Number(e.start.slice(0, 2)) / 2) * 2);
  const floatingOn = (key: string, category = 'all') => eventsOn(key, category).filter(e => weekPlacement(e, key) === 'floating');
  let clockTimer: number, refreshTimer: number;
  async function reload() {
    clearTimeout(refreshTimer);
    const current = ++generation;
    controller?.abort();
    const active = new AbortController(); controller = active;
    error.value = ''; loading.value = true;
    const timeout = setTimeout(() => {
      if (current !== generation) return;
      generation++;
      active.abort();
      error.value = '活动读取超时，请重试。';
      loading.value = false;
    }, 10_000);
    try {
      const result = await fetchCalendar(start.value, end.value, active.signal, undated.value);
      if (current === generation) {
        events.value = result.map(calendarEvent);
        hasSnapshot.value = true;
      }
    } catch (cause) {
      if (current === generation) error.value = cause instanceof Error ? cause.message : '活动读取失败。';
    } finally {
      clearTimeout(timeout);
      if (current === generation) loading.value = false;
    }
  }
  watch([start, end, undated], () => {
    events.value = [];
    hasSnapshot.value = false;
    void reload();
  }, { immediate: true });

  let stopNativeResume: (() => void) | undefined;
  function queueRefresh() {
    clearTimeout(refreshTimer);
    refreshTimer = window.setTimeout(() => { if (!document.hidden) void reload(); }, 100);
  }
  function checkDay() {
    clearTimeout(clockTimer);
    if (document.hidden) return;
    const now = Date.now();
    const key = dayOf(now);
    if (key !== today.value) {
      today.value = key;
      queueRefresh();
    }
    clockTimer = window.setTimeout(checkDay, nextDayCheck(now));
  }
  function resume() {
    checkDay();
    if (!document.hidden) queueRefresh();
  }
  function pageShown(event: PageTransitionEvent) {
    if (event.persisted) resume();
  }
  onMounted(() => {
    checkDay();
    document.addEventListener('visibilitychange', resume);
    window.addEventListener('focus', resume);
    window.addEventListener('online', resume);
    window.addEventListener('pageshow', pageShown);
    stopNativeResume = onNativeResume(resume);
  });
  onBeforeUnmount(() => {
    generation++;
    controller?.abort();
    clearTimeout(clockTimer);
    clearTimeout(refreshTimer);
    document.removeEventListener('visibilitychange', resume);
    window.removeEventListener('focus', resume);
    window.removeEventListener('online', resume);
    window.removeEventListener('pageshow', pageShown);
    stopNativeResume?.();
  });
  return { events, loading, error, hasSnapshot, reload, filters, categoryOf, eventsOn, marksOn, chipAt, floatingOn };
}
