import { api, errorMessage } from "@/lib/api/client";

const WARNING =
  "Its recordings, transcripts, replies and feedback will be removed. This cannot be undone.";

/** Asks before deleting (FR-100). ``name`` says which session, where several are listed. */
export function confirmDelete(name?: string): boolean {
  return window.confirm(`Delete ${name ? `“${name}”` : "this session"}? ${WARNING}`);
}

/** Deletes a session everywhere at once. Returns an error message, or null when it is gone
 * (also if it was already deleted, e.g. in another tab). */
export async function deleteSession(sessionId: string): Promise<string | null> {
  try {
    const { error, response } = await api.DELETE("/api/v1/sessions/{session_id}", {
      params: { path: { session_id: sessionId } },
    });
    if (response.ok || response.status === 404) return null;
    return errorMessage(error, "Could not delete the session.");
  } catch {
    return "Could not delete the session. Check the connection and try again.";
  }
}
