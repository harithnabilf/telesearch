// Talks to the TeleSearch server. Every failure becomes an ApiError with a
// message that can be shown as it is.

export class ApiError extends Error {
  constructor(message, code) {
    super(message);
    this.code = code;
  }
}

export async function api(method, path, body) {
  let response;
  try {
    response = await fetch(path, {
      method,
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError("TeleSearch is not running. Start it again, then reload this page.", "stopped");
  }
  const answer = await response.json().catch(() => null);
  if (!response.ok) {
    throw new ApiError(answer?.message ?? "TeleSearch had a problem. The terminal shows the details.", answer?.code);
  }
  return answer;
}
