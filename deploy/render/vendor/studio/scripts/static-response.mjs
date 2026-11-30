const pages = new Map([
  ["/", "/index.html"],
  ["/index", "/index.html"],
]);

export function staticResponse(assets, request, selected = request, bodyFor) {
  const method = selected instanceof Request ? selected.method : request.method;
  if (method !== "GET" && method !== "HEAD") {
    return new Response("Method not allowed", {status: 405, headers: {Allow: "GET, HEAD"}});
  }
  const url = selected instanceof Request ? new URL(selected.url) : new URL(selected, request.url);
  let pathname;
  try {
    pathname = decodeURI(url.pathname);
  } catch {
    return new Response("Malformed URL", {status: 400});
  }

  if (["/studio", "/studio/", "/studio.html", "/studio.html/"].includes(pathname)) {
    return Response.redirect(new URL("/", url).href, 302);
  }
  // The chat page uses relative asset links.
  if (pathname === "/index/") {
    url.pathname = pathname.slice(0, -1);
    return Response.redirect(url.href, 308);
  }
  const asset = assets[pages.get(pathname) || pathname];
  if (!asset) return new Response("Not found", {status: 404});

  const headers = new Headers({
    "Content-Type": asset.type,
    "Cache-Control": "public, max-age=0, must-revalidate",
    "ETag": asset.etag,
    "X-Content-Type-Options": "nosniff",
  });
  const requestHeaders = selected instanceof Request ? selected.headers : request.headers;
  const validators = (requestHeaders.get("If-None-Match") || "").split(",");
  if (validators.some(value => value.trim() === "*" || value.trim().replace(/^W\//, "") === asset.etag)) {
    return new Response(null, {status: 304, headers});
  }
  headers.set("Content-Length", String(asset.size));
  const bytes = method === "HEAD" ? null : bodyFor ? bodyFor(asset) : asset.binary
    ? Uint8Array.from(atob(asset.body), char => char.charCodeAt(0))
    : asset.body;
  return new Response(bytes, {headers});
}

