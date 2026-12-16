// @ts-check
import { rehypeHeadingIds, unified } from "@astrojs/markdown-remark";
import sitemap from "@astrojs/sitemap";
import { defineConfig } from "astro/config";
import { SITE_BASE, SITE_ORIGIN } from "./src/lib/contract.mjs";
import {
  rehypeAlerts,
  rehypeCustomHeadingIds,
  rehypeDocLinks,
  rehypeHeadingLinks,
  rehypeTableScroll,
  rehypeTaskListLabels,
} from "./src/lib/doc-links.mjs";

export default defineConfig({
  site: SITE_ORIGIN,
  base: SITE_BASE,
  trailingSlash: "always",
  output: "static",
  build: { format: "directory" },
  integrations: [
    sitemap({
      // Search is a utility page with no content of its own.
      filter: (page) => !page.endsWith("/search/"),
    }),
  ],
  markdown: {
    // Code colours come from the theme tokens (src/styles/global.css), so
    // both themes share one highlighted HTML.
    shikiConfig: { theme: "css-variables", wrap: false },
    processor: unified({
      rehypePlugins: [
        rehypeDocLinks,
        rehypeAlerts,
        rehypeTaskListLabels,
        rehypeCustomHeadingIds,
        // Ids first, so the heading links below can point at them.
        rehypeHeadingIds,
        rehypeHeadingLinks,
        rehypeTableScroll,
      ],
    }),
  },
  vite: {
    build: { assetsInlineLimit: 0 },
  },
});
