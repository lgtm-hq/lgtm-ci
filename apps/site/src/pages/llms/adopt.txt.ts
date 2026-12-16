import type { APIRoute } from "astro";
import { adoptTxt } from "../../lib/agent-data";

/** Single-fetch adoption packet for AI assistants. */
export const GET: APIRoute = async () =>
  new Response(await adoptTxt(), { headers: { "Content-Type": "text/plain; charset=utf-8" } });
