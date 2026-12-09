import { isActivityId } from '../../api/activity-contract';
import campus from '../../assets/maps/campus.json';

export function activityMapRoute(id?: string | null, buildingId?: string | null) {
  if (!isActivityId(id) || !buildingId || !campus.buildings.some(building => building.id === buildingId)) return null;
  return { path: '/map', query: { activity: id } };
}
