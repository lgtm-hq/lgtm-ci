/**
 * Raw Markdown mirror of every doc route: /docs/<route>.md is the source file
 * under docs/, byte for byte. Agents read these instead of scraping HTML;
 * scripts/verify-agent-artifacts.mjs checks the 1:1 parity with the HTML pages.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { APIRoute, GetStaticPaths } from "astro";
import { DOCS_DIR } from "../lib/contract.mjs";
import type { DocInfo } from "../lib/docs";
import { allDocs } from "../lib/site-data";

export const getStaticPaths = (async () => {
  const docs = await allDocs();
  return docs.map((doc) => ({ params: { route: doc.segment }, props: { doc } }));
}) satisfies GetStaticPaths;

export const GET: APIRoute<{ doc: DocInfo }> = ({ props }) =>
  new Response(readFileSync(join(DOCS_DIR, props.doc.path)), {
    headers: { "Content-Type": "text/markdown; charset=utf-8" },
  });
