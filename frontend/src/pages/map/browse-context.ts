// Restore only the same browser history entry. Never persist a user's map view.
export function createBrowseContext<T>() {
  let saved: { position: number; value: T } | null = null;
  return {
    clear() { saved = null; },
    save(position: unknown, value: T) {
      saved = typeof position === 'number' && Number.isInteger(position) ? { position, value: JSON.parse(JSON.stringify(value)) as T } : null;
    },
    take(position: unknown): T | null {
      const previous = saved; saved = null;
      return previous && previous.position === position ? previous.value : null;
    },
  };
}
export interface MapBrowseContext {
  mode: string; search: string; selected: string | null; floor: number; room: string | null;
  radius: number; keyword: string; today: boolean; liveId: string | null;
  drawer: string; drawerScroll: number; drawerBeforeSelection: string | null;
  planView: { center: number[]; scale: number } | null;
  sceneView: { position: number[]; target: number[] } | null;
}
export const mapBrowseContext = createBrowseContext<MapBrowseContext>();
