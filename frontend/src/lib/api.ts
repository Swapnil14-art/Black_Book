export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (!(options.body instanceof FormData) && options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`${API_URL}${path}`, {
    ...options,
    headers,
  });

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const err = await res.json();
      if (typeof err.detail === "string") {
        detail = err.detail;
      } else if (Array.isArray(err.detail)) {
        detail = err.detail
          .map((e: { loc?: (string | number)[]; msg?: string }) => {
            const field = e.loc?.slice(1).join(".") ?? "field";
            return `${field}: ${e.msg ?? "invalid"}`;
          })
          .join(" | ");
      } else if (err.detail?.message) {
        detail = err.detail.message;
      }
    } catch {
      // ignore non-JSON error bodies
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export async function downloadExport(
  examId: string,
  format: "xlsx" | "pdf",
  type: "co_attainment" | "raw_marks"
): Promise<void> {
  const res = await fetch(
    `${API_URL}/api/exams/${examId}/export?format=${format}&type=${type}`
  );
  if (!res.ok) {
    let msg = `Export failed (${res.status})`;
    try {
      const err = await res.json();
      if (typeof err.detail === "string") msg = err.detail;
    } catch {
      // ignore
    }
    throw new Error(msg);
  }
  const blob = await res.blob();
  const disposition = res.headers.get("Content-Disposition") ?? "";
  const match = disposition.match(/filename="([^"]+)"/);
  const filename = match?.[1] ?? `export.${format}`;

  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export function getAnswerSheetUrl(examId: string, sheetId: string, download = false): string {
  return `${API_URL}/api/exams/${examId}/answer-sheets/${sheetId}/file?download=${download ? "true" : "false"}`;
}
