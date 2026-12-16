import type { APIRoute } from "astro";
import { llmsTxt } from "../lib/agent-data";

/** Router for AI assistants: rules, verification and where to read next. */
export const GET: APIRoute = async () =>
  new Response(await llmsTxt(), { headers: { "Content-Type": "text/plain; charset=utf-8" } });
