import { computed, onBeforeUnmount, ref, watch, type Ref } from 'vue';

import { fetchCalendar, activityLocationLabel, type ActivityDetail } from '../../api/activities';
import { occursOn, clockOf, timeLabel, gridPlacement } from './time';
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
export function useCalendarActivities(start: Ref<string>, end: Ref<string>, undated: Ref<boolean>) {
  const events = ref<Event[]>([]), loading = ref(false), error = ref('');
  let controller: AbortController | null = null, generation = 0;
  const publishers = computed(() => [...new Map(events.value.map(e => [e.platform, e.source_name || e.platform])).entries()]
    .sort(([a], [b]) => a.localeCompare(b)).map(([id, label], i) => ({ id, label: label.replace(/^北京大学/, ''), ...styles[i % styles.length] })));
  const filters = computed(() => [{ id: 'all', label: '全部', pencil: 'yellow', icon: 'people' }, ...publishers.value]);
  const categoryOf = (event: Event) => publishers.value.find(p => p.id === event.platform) || filters.value[0];
  const eventsOn = (key: string, category = 'all') => events.value.filter(e => (undated.value || occursOn(e, key)) && (category === 'all' || e.platform === category));
  const marksOn = (key: string, category = 'all') => {
    const marked = eventsOn(key, category).filter(event => gridPlacement(event, key) !== null);
    return [...new Map(marked.map(event => [event.platform, categoryOf(event)])).values()];
  };
  const chipAt = (key: string, hour: number, category = 'all') => eventsOn(key, category).filter(e => gridPlacement(e, key) === 'timed' && e.start && hour === Math.floor(Number(e.start.slice(0, 2)) / 2) * 2);
  const floatingOn = (key: string, category = 'all') => eventsOn(key, category).filter(e => gridPlacement(e, key) === 'floating');
  async function reload() {
    const current = ++generation;
    controller?.abort();
    const active = new AbortController(); controller = active;
    events.value = []; error.value = ''; loading.value = true;
    const timeout = setTimeout(() => active.abort(), 10_000);
    try {
      const result = await fetchCalendar(start.value, end.value, active.signal, undated.value);
      if (current === generation) events.value = result.map(calendarEvent);
    } catch (cause) {
      if (current === generation) error.value = active.signal.aborted ? '活动读取超时，请重试。' : cause instanceof Error ? cause.message : '活动读取失败。';
    } finally {
      clearTimeout(timeout);
      if (current === generation) loading.value = false;
    }
  }
  watch([start, end, undated], reload, { immediate: true });
  onBeforeUnmount(() => { generation++; controller?.abort(); });
  return { events, loading, error, reload, filters, categoryOf, eventsOn, marksOn, chipAt, floatingOn };
}
