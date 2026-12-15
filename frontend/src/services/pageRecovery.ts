const entry = 'script[type="module"][src]';
const retryKey = "cora:page-recovery";

export async function recoverPage(error: unknown, stillActive: () => boolean) {
  if (!(error instanceof Error) ||
      !/dynamically imported module|importing a module script|module script failed|preload CSS|Loading chunk/i.test(error.message)) return;
  try {
    const current = document.querySelector(entry)?.getAttribute("src");
    const response = await fetch("/", {cache: "no-store", signal: AbortSignal.timeout(6000)});
    if (!response.ok) return;
    const html = new DOMParser().parseFromString(await response.text(), "text/html");
    const next = html.querySelector(entry)?.getAttribute("src");
    if (!current || !next || current === next || !stillActive()) return;
    if (Date.now() - Number(sessionStorage.getItem(retryKey)) < 60000) return;
    sessionStorage.setItem(retryKey, String(Date.now()));
    location.reload();
  } catch {
    // Offline or blocked storage: keep navigation and manual recovery available.
  }
}
