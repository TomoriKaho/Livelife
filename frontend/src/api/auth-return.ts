export const accountPanes = ['favorites', 'profile', 'interests', 'permissions'] as const;
export function accountPane(value: unknown): typeof accountPanes[number] | null {
  return typeof value === 'string' && accountPanes.includes(value as typeof accountPanes[number])
    ? value as typeof accountPanes[number] : null;
}
/** Only explicitly supported account panels may be used as login destinations. */
export function safeReturnTo(value: unknown): string | null {
  if (typeof value !== 'string' || /[\\\s#]/.test(value)) return null;
  const match = /^(\/more)(?:\?(.+))?$/.exec(value);
  if (!match) return null;
  if (!match[2]) return '/more';
  const params = new URLSearchParams(match[2]);
  if ([...params.keys()].length !== 1 || !params.has('pane')) return null;
  const pane = accountPane(params.get('pane'));
  return pane ? `/more?pane=${pane}` : null;
}
