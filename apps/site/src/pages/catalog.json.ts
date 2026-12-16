import type { APIRoute } from "astro";
import { catalogJson } from "../lib/agent-data";

/** Machine-readable catalog; schema at /schemas/catalog.schema.json. */
export const GET: APIRoute = async () =>
  new Response(`${JSON.stringify(await catalogJson(), null, 2)}\n`, {
    headers: { "Content-Type": "application/json; charset=utf-8" },
  });
