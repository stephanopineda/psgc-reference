import { Hono } from "hono";
import { cors } from "hono/cors";
import type { Bindings } from "./config/env";
import { ApiError } from "./domain/errors";
import health from "./routes/health";
import locations from "./routes/locations";
import geographicLevels from "./routes/geographicLevels";
import records from "./routes/records";
import releases from "./routes/releases";

const app = new Hono<{ Bindings: Bindings }>();

app.use("*", cors());

app.use("/v1/*", async (context, next) => {
  const isGet = context.req.method === "GET";
  const edgeCache =
    typeof caches !== "undefined" && "default" in caches
      ? (caches as unknown as { default: Cache }).default
      : undefined;
  const cacheKey = isGet ? new Request(context.req.url, { method: "GET" }) : undefined;

  if (edgeCache && cacheKey) {
    try {
      const cached = await edgeCache.match(cacheKey);
      if (cached) {
        return cached;
      }
    } catch {
      // Fall through to handler if Cache API is unavailable in the current runtime
    }
  }

  await next();

  if (isGet && context.res.status === 200) {
    context.res.headers.set(
      "Cache-Control",
      "public, max-age=3600, s-maxage=86400, stale-while-revalidate=604800",
    );

    if (edgeCache && cacheKey) {
      try {
        const clone = context.res.clone();
        if (context.executionCtx?.waitUntil) {
          context.executionCtx.waitUntil(edgeCache.put(cacheKey, clone));
        } else {
          await edgeCache.put(cacheKey, clone);
        }
      } catch {
        // Ignore cache write errors in non-Workers test environments
      }
    }
  }
});

app.route("/healthz", health);
app.route("/v1/releases", releases);
app.route("/v1/geographic-levels", geographicLevels);
app.route("/v1/records", records);
app.route("/v1/locations", locations);

app.notFound((context) =>
  context.json(
    {
      error: {
        code: "NOT_FOUND",
        message: "The requested endpoint does not exist.",
      },
    },
    404,
  ),
);

app.onError((error, context) => {
  if (error instanceof ApiError) {
    return context.json(
      {
        error: {
          code: error.code,
          message: error.message,
          ...(error.details === undefined ? {} : { details: error.details }),
        },
      },
      error.status,
    );
  }

  console.error("Unhandled API error:", error);

  return context.json(
    {
      error: {
        code: "INTERNAL_SERVER_ERROR",
        message: "An unexpected error occurred.",
      },
    },
    500,
  );
});

export default app;
