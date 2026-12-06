export class AgentHttpError extends Error {
  readonly resetAt?: string;

  constructor(code: string, resetAt?: string) {
    super(code);
    this.resetAt = resetAt;
  }
}

export async function readAgentHttpError(response: Response): Promise<AgentHttpError> {
  const body = await response.json().catch(() => null);
  const code = body?.detail?.code;
  const reset = body?.detail?.reset_at;
  const hasTimeZone = typeof reset === 'string' && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(reset);
  return new AgentHttpError(
    typeof code === 'string' && code ? code : `http_${response.status}`,
    response.status === 429 && hasTimeZone && Number.isFinite(Date.parse(reset)) ? reset : undefined,
  );
}
