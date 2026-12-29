/** Calls the API from the browser. Throws an Error whose message can be shown to the operator. */
export async function send<T>(path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method: body === undefined ? "GET" : "POST",
      headers: body === undefined ? undefined : { "content-type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new Error("The dashboard could not be reached. Check your connection.");
  }
  if (response.status === 401) signInAgain();
  const result: unknown = await response.json().catch(() => null);
  if (!response.ok) throw new Error(reason(result) ?? "The API did not accept that. Try again.");
  return result as T;
}

/** The session has ended. Loads a new page, so nothing from the old session stays on screen. */
export function signInAgain() {
  if (location.pathname !== "/sign-in") location.assign(`/sign-in?next=${encodeURIComponent(location.pathname + location.search)}`);
}

function reason(result: unknown): string | null {
  const detail = (result as { detail?: unknown } | null)?.detail;
  return typeof detail === "string" ? detail : null;
}

export function message(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong. Try again.";
}
