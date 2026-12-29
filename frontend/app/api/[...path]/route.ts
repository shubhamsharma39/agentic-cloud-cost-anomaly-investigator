import { BACKEND_URL } from "@/lib/api";

export const dynamic = "force-dynamic";

/** Passes browser requests to the API, so the API address stays a server-side runtime setting. */
async function forward(request: Request, { params }: { params: Promise<{ path: string[] }> }) {
  const origin = request.headers.get("origin");
  const host = request.headers.get("host") ?? "";
  if (origin && (!URL.canParse(origin) || new URL(origin).host !== host)) {
    return Response.json({ detail: "Cross-site requests are not allowed." }, { status: 403 });
  }
  const { path } = await params;
  const target = `${BACKEND_URL}/api/${path.map(encodeURIComponent).join("/")}${new URL(request.url).search}`;
  try {
    const upstream = await fetch(target, {
      method: request.method,
      headers: {
        "content-type": request.headers.get("content-type") ?? "application/json",
        cookie: request.headers.get("cookie") ?? "",
        "x-forwarded-host": host,
      },
      body: request.method === "GET" ? undefined : await request.text(),
      cache: "no-store",
      redirect: "manual", // Signing in sends the browser elsewhere, not this server.
      signal: request.signal,
    });
    const headers = new Headers({
      "content-type": upstream.headers.get("content-type") ?? "application/json",
      "cache-control": "private, no-store, no-transform",
    });
    const download = upstream.headers.get("content-disposition");
    if (download) headers.set("content-disposition", download);
    const location = upstream.headers.get("location");
    if (location) headers.set("location", location);
    for (const cookie of upstream.headers.getSetCookie()) headers.append("set-cookie", cookie);
    return new Response(upstream.body, { status: upstream.status, headers });
  } catch {
    return Response.json({ detail: "The API is not reachable." }, { status: 502 });
  }
}

export { forward as GET, forward as POST };
