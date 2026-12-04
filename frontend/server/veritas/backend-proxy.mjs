/** Same-origin transport to the owner-configured FastAPI service. Never expose its token. */
const json = (body, status = 200) => new Response(JSON.stringify(body), {
  status, headers: {"content-type": "application/json; charset=utf-8", "cache-control": "no-store"},
});
const routes = {"/api/research/health": ["GET", "/health"], "/api/research/analyze": ["POST", "/api/analyze"]};
let active = 0;

export async function proxyBackend(request, env, {allowLocal = false, fetcher = fetch} = {}) {
  const url = new URL(request.url);
  const route = routes[url.pathname];
  if (!route) return json({detail: "Unknown research endpoint."}, 404);
  if (request.method !== route[0]) return json({detail: "Method not allowed."}, 405);
  let upstream;
  try {
    upstream = new URL(env.VERITAS_BACKEND_URL || "");
    const local = ["localhost", "127.0.0.1", "[::1]"].includes(upstream.hostname);
    if (upstream.username || upstream.password || upstream.search || upstream.hash || upstream.pathname !== "/" ||
        (local ? !allowLocal : upstream.protocol !== "https:") || (local && !["http:", "https:"].includes(upstream.protocol))) throw Error();
  } catch {
    return json({detail: "Configure VERITAS_BACKEND_URL with the FastAPI ngrok HTTPS origin in the server environment."}, 503);
  }
  const token = env.VERITAS_BACKEND_TOKEN;
  if (!token && !allowLocal) return json({detail: "The server's VERITAS_BACKEND_TOKEN has not been configured."}, 503);
  const analysis = request.method === "POST";
  if (analysis) {
    if (request.headers.get("sec-fetch-site") === "cross-site" || request.headers.get("x-veritas-request") !== "1") {
      return json({detail: "Use the same-origin VERITAS application to start an investigation."}, 403);
    }
    if (!request.headers.get("content-type")?.startsWith("multipart/form-data;")) return json({detail: "Expected multipart form data."}, 415);
    if (Number(request.headers.get("content-length") || 0) > 100 * 1024 * 1024) return json({detail: "Upload exceeds this host's 100 MB request limit."}, 413);
    if (active >= 2) return json({detail: "The laptop is busy running investigations. Please retry after one finishes."}, 429);
    active++;
  }
  const controller = new AbortController();
  const duration = analysis ? Math.min(600_000, Math.max(30_000, Number(env.VERITAS_RESEARCH_TIMEOUT_MS) || 300_000)) : 10_000;
  let timedOut = false;
  const timer = setTimeout(() => { timedOut = true; controller.abort(); }, duration);
  const abort = () => controller.abort();
  request.signal.addEventListener("abort", abort, {once: true});
  try {
    const headers = new Headers({accept: "application/json", "ngrok-skip-browser-warning": "true"});
    if (token) headers.set("authorization", `Bearer ${token}`);
    if (analysis) headers.set("content-type", request.headers.get("content-type"));
    const response = await fetcher(new URL(route[1], upstream), {
      method: request.method, headers, body: analysis ? request.body : undefined,
      redirect: "manual", signal: controller.signal, ...(analysis ? {duplex: "half"} : {}),
    });
    if (response.status === 401 || response.status === 403) return json({detail: "FastAPI rejected authentication. Use the same backend token in the Site and Windows backend."}, 502);
    if (response.status >= 300 && response.status < 400) return json({detail: "The ngrok endpoint redirected unexpectedly. Check VERITAS_BACKEND_URL."}, 502);
    if (!response.headers.get("content-type")?.includes("application/json")) return json({detail: "The ngrok tunnel did not return FastAPI JSON. Check the tunnel and FastAPI port 8000."}, 502);
    const data = await response.json();
    if (!response.ok) {
      if (response.status === 422 || response.status === 400 || response.status === 413) return json({detail: typeof data.detail === "string" ? data.detail : "Invalid investigation input."}, response.status);
      if (response.status === 503) return json({detail: "The laptop backend is reachable but not ready. Check its API configuration and LM Studio."}, 503);
      if (response.status === 504) return json({detail: "The research backend timed out. Try a shorter claim or restart an overloaded model."}, 504);
      return json({detail: "The local research backend reported an error. Check its terminal logs."}, 502);
    }
    if (!analysis) {
      if (data.service !== "veritas-research") return json({detail: "The tunnel is not pointing at the VERITAS FastAPI backend."}, 502);
      return json({status: data.status, service: data.service, backend_reachable: true,
        ready: typeof data.ready === "boolean" ? data.ready : null,
        llm_configured: Boolean(data.llm_configured), llm_reachable: data.llm_reachable ?? null,
        llm_model_loaded: data.llm_model_loaded ?? null, llm_model: data.llm_model,
        tavily_configured: Boolean(data.tavily_configured), firecrawl_configured: Boolean(data.firecrawl_configured)});
    }
    if (!data || typeof data.id !== "string" || !Array.isArray(data.claims) || !Array.isArray(data.sources)) {
      return json({detail: "FastAPI returned an incompatible analysis response. Pull the latest VERITAS backend."}, 502);
    }
    return json(data);
  } catch {
    return json({detail: timedOut ? "Investigation timed out waiting for your local backend. Try a shorter claim." : "Cannot reach your laptop through ngrok. Check that the tunnel and FastAPI are still running."}, timedOut ? 504 : 502);
  } finally {
    clearTimeout(timer);
    request.signal.removeEventListener("abort", abort);
    if (analysis) active--;
  }
}
