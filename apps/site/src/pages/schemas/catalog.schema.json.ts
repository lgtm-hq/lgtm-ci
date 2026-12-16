import type { APIRoute } from "astro";
import schema from "../../schemas/catalog.schema.json";

/** Publishes the catalog.json schema from its single source file. */
export const GET: APIRoute = () =>
  new Response(`${JSON.stringify(schema, null, 2)}\n`, {
    headers: { "Content-Type": "application/schema+json; charset=utf-8" },
  });
