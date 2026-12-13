const BASE = "https://llofficial-cardgame.com/wordpress/wp-content/images/cardlist/";
const MAX_BYTES = 5 * 1024 * 1024;
const MIME = new Set(["image/png", "image/jpeg", "image/webp", "image/gif"]);

function error(status, message) {
  return new Response(message, {
    status,
    headers: {
      "Content-Type": "text/plain; charset=utf-8",
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff"
    }
  });
}

function validPath(path) {
  return typeof path === "string" && path.length <= 240 &&
    /^(?:[A-Za-z0-9_!.()-]+\/){0,5}[A-Za-z0-9_!.()-]+\.(?:png|jpe?g|webp|gif)$/i.test(path) &&
    path.split("/").every(part => part !== "." && part !== "..");
}

function imageType(bytes) {
  if (bytes.length >= 8 && [137,80,78,71,13,10,26,10].every((v,i) => bytes[i] === v)) return "image/png";
  if (bytes.length >= 3 && bytes[0] === 255 && bytes[1] === 216 && bytes[2] === 255) return "image/jpeg";
  const ascii = (offset, value) => [...value].every((c,i) => bytes[offset+i] === c.charCodeAt(0));
  if (bytes.length >= 12 && ascii(0,"RIFF") && ascii(8,"WEBP")) return "image/webp";
  if (bytes.length >= 6 && (ascii(0,"GIF87a") || ascii(0,"GIF89a"))) return "image/gif";
  return null;
}

function cacheHeader(response) {
  const cc = response.headers.get("cache-control") || "";
  if (/\b(?:private|no-store|no-cache)\b/i.test(cc)) return "no-store";
  const m = cc.match(/(?:^|,)\s*max-age\s*=\s*(\d+)/i);
  if (!m || Number(m[1]) <= 0 || response.headers.has("set-cookie")) return "no-store";
  return "public, max-age=" + Math.min(Number(m[1]),3600);
}

export async function onRequest({request}) {
  const incoming = new URL(request.url);

  if (request.method !== "GET") return error(405,"Method not allowed");

  const origin = request.headers.get("origin");
  const site = request.headers.get("sec-fetch-site");

  if ((origin && origin !== incoming.origin) ||
      (site && site !== "same-origin" && site !== "none"))
    return error(403,"Same-origin requests only");

  const path = incoming.searchParams.get("path");

  if (!validPath(path) || [...incoming.searchParams.keys()].length !== 1)
    return error(400,"Invalid card image path");

  const source = new URL(BASE + path);

  if (!source.href.startsWith(BASE))
    return error(400,"Invalid card image path");

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(),12000);
  let upstream;

  try {
    upstream = await fetch(source.href, {
      method:"GET",
      redirect:"manual",
      signal:controller.signal,
      headers:{"Accept":"image/png,image/jpeg,image/webp,image/gif"}
    });

    if (upstream.status !== 200) {
      // Temporary diagnostics: only public card paths and selected response metadata.
      const responseHeaders = {};
      for (const name of ["content-type", "server", "cache-control", "cf-cache-status", "cf-ray", "age", "via", "x-cache"]) {
        const value = upstream.headers.get(name);
        if (value !== null) responseHeaders[name] = value.slice(0, 160);
      }
      console.warn("CARD_IMAGE_UPSTREAM_FAILURE", JSON.stringify({
        path,
        status: upstream.status,
        responseHeaders
      }));
      await upstream.body?.cancel();
      return error(
        [403,404,429].includes(upstream.status) ? upstream.status : 502,
        "Card image source returned HTTP " + upstream.status
      );
    }

    const mime = (upstream.headers.get("content-type") || "").split(";")[0].trim().toLowerCase();
    const length = Number(upstream.headers.get("content-length") || 0);

    if (!MIME.has(mime) || !upstream.body || length > MAX_BYTES) {
      await upstream.body?.cancel();
      return error(502,"Unsupported card image");
    }

    const reader = upstream.body.getReader();
    const chunks = [];
    let size = 0;

    try {
      while (true) {
        const {done,value} = await reader.read();
        if (done) break;

        size += value.byteLength;

        if (size > MAX_BYTES) {
          await reader.cancel();
          return error(413,"Card image is too large");
        }

        chunks.push(value);
      }
    } finally {
      reader.releaseLock();
    }

    const bytes = new Uint8Array(size);
    let offset = 0;

    for (const chunk of chunks) {
      bytes.set(chunk,offset);
      offset += chunk.byteLength;
    }

    if (imageType(bytes) !== mime)
      return error(502,"Invalid card image data");

    return new Response(bytes,{
      status:200,
      headers:{
        "Content-Type":mime,
        "Content-Length":String(size),
        "Cache-Control":cacheHeader(upstream),
        "X-Content-Type-Options":"nosniff",
        "Cross-Origin-Resource-Policy":"same-origin",
        "Content-Security-Policy":"default-src 'none'; sandbox"
      }
    });

  } catch(e) {
    if (upstream?.body && !upstream.body.locked)
      await upstream.body.cancel().catch(()=>{});

    return error(
      controller.signal.aborted ? 504 : 502,
      "Unable to retrieve card image"
    );

  } finally {
    clearTimeout(timer);
  }
}
