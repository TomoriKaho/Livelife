// Demo routes only. Account favorites live in state/favorites.ts.
export const activityMapRoute = item => ({ path: '/map', query: { activity: item.id } });
export { activityDetailRoute } from '../api/activity-contract.ts';
