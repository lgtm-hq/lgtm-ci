/**
 * The raw Markdown mirror of a doc page: the source file with only its link
 * destinations rewritten (resolveMirrorHref), every other byte as written.
 *
 * The source links relative to its own path under docs/, but the mirror is
 * served at the page's route plus .md (docs/README.md at /docs.md,
 * docs/actions/README.md at /docs/actions.md), where those relative links
 * would point elsewhere. The destinations are found with remark, so links in
 * code spans and fenced blocks are left alone, and are replaced by absolute
 * URLs: the .md mirror of a published doc, or the file on GitHub.
 */
import remarkGfm from "remark-gfm";
import remarkParse from "remark-parse";
import { unified } from "unified";
import { resolveMirrorHref } from "./doc-links.mjs";

const parser = unified().use(remarkParse).use(remarkGfm);

/** Visit every mdast node, depth first. */
function visit(node, visitor) {
  visitor(node);
  for (const child of node.children ?? []) visit(child, visitor);
}

/**
 * Character range [start, end) of a link, image or definition destination
 * inside `source`, or null when it cannot be located exactly. Autolinks
 * (<https://...>) and literal URLs have no `](` and return null: they are
 * absolute already.
 */
export function destinationRange(source, node) {
  const start = node.position?.start?.offset;
  const end = node.position?.end?.offset;
  if (start === undefined || end === undefined) return null;
  const open = node.type === "image" ? start + 1 : start;
  if (source[open] !== "[") return null;
  // The label ends at its balanced closing bracket: link text and image
  // descriptions may hold brackets, escapes and code spans.
  const close = labelEnd(source, open, end);
  if (close === null) return null;
  const lead = node.type === "definition" ? ":" : "(";
  if (source[close + 1] !== lead) return null;
  // Up to one line ending (LF, CRLF or a lone CR) of whitespace may precede
  // the destination.
  let from = close + 2;
  while (source[from] === " " || source[from] === "\t") from += 1;
  if (source[from] === "\r") from += source[from + 1] === "\n" ? 2 : 1;
  else if (source[from] === "\n") from += 1;
  while (source[from] === " " || source[from] === "\t") from += 1;
  const to = destinationEnd(source, from, end, node.type === "definition");
  return to === null || to === from ? null : [from, to];
}

/**
 * End index (exclusive) of the destination starting at `from`, per
 * CommonMark: `<...>` without a line break, or a run without spaces or
 * control characters whose parentheses balance (backslash escapes count as
 * literals). Null when the destination is malformed or does not end before
 * `limit`. A definition's destination may also hold unbalanced parentheses.
 */
export function destinationEnd(source, from, limit, definition = false) {
  if (source[from] === "<") {
    for (let i = from + 1; i < limit; i += 1) {
      if (source[i] === "\n" || source[i] === "\r" || source[i] === "<") return null;
      if (source[i] === "\\") i += 1;
      else if (source[i] === ">") return i + 1;
    }
    return null;
  }
  let depth = 0;
  let i = from;
  for (; i < limit; i += 1) {
    const char = source[i] ?? "";
    if (char === "\\" && i + 1 < limit && /[!-/:-@[-`{-~]/.test(source[i + 1] ?? "")) {
      i += 1;
    } else if (char === " " || char.charCodeAt(0) <= 0x1f || char.charCodeAt(0) === 0x7f) {
      // A space or an ASCII control character (tab and line break included).
      break;
    } else if (char === "(") {
      depth += 1;
    } else if (char === ")") {
      if (depth > 0) depth -= 1;
      else if (!definition) break;
    }
  }
  return depth === 0 || definition ? i : null;
}

/**
 * Index of the `]` that closes the `[` at `open`, skipping escaped
 * characters, code spans and nested brackets; null when there is none
 * before `limit`.
 */
export function labelEnd(source, open, limit = source.length) {
  let depth = 0;
  for (let i = open; i < limit; i += 1) {
    const char = source[i];
    if (char === "\\") {
      i += 1;
    } else if (char === "`") {
      let run = 1;
      while (source[i + run] === "`") run += 1;
      const fence = "`".repeat(run);
      const closing = source.indexOf(fence, i + run);
      if (closing !== -1 && closing < limit) i = closing + run - 1;
      else i += run - 1;
    } else if (char === "[") {
      depth += 1;
    } else if (char === "]") {
      depth -= 1;
      if (depth === 0) return i;
    }
  }
  return null;
}

/** Whether every parenthesis in `text` is closed in order. */
function balancedParens(text) {
  let depth = 0;
  for (const char of text) {
    if (char === "(") depth += 1;
    else if (char === ")" && (depth -= 1) < 0) return false;
  }
  return depth === 0;
}

/**
 * Write a URL as a Markdown link destination that parses back to exactly
 * that URL: bare when it can be (no space, control character, `<`, `>`,
 * backslash or unbalanced parenthesis), else in angle brackets with `\`,
 * `<` and `>` escaped. Ampersands are escaped as `&amp;` in both forms so
 * character references such as `&copy;` are not decoded twice on a round trip.
 * `bracketed` keeps an author's angle brackets.
 * A line break cannot appear in a destination and is percent-encoded.
 */
export function serializeDestination(url, bracketed = false) {
  const safe = url.replace(/\r/g, "%0D").replace(/\n/g, "%0A");
  // Whitespace or a control character forces brackets; written as char codes
  // because a control-character class trips eslint's no-control-regex.
  const plain =
    !bracketed &&
    ![...safe].some((char) => char.charCodeAt(0) <= 0x20 || char.charCodeAt(0) === 0x7f) &&
    !/[<>\\]/.test(safe) &&
    balancedParens(safe);
  const escaped = safe.replace(/&/g, "&amp;");
  return plain ? escaped : `<${escaped.replace(/[\\<>]/g, "\\$&")}>`;
}

/**
 * Rewrite the link destinations of `source` (the Markdown file at the
 * repository path `fromRepoPath`) for its mirror. Inline links, images and
 * reference definitions are rewritten; autolinks and bare URLs are already
 * absolute. The destination is resolved as Markdown reads it (the parsed
 * `url`, escapes removed), and the result is written back so it parses to
 * that URL, replacing only the destination's source range. Returns the
 * rewritten text and the destinations it changed.
 */
export function mirrorMarkdown(source, fromRepoPath, kindOf) {
  const tree = parser.parse(source);
  /** @type {{ start: number, end: number, from: string, to: string }[]} */
  const edits = [];
  visit(tree, (node) => {
    if (!["link", "image", "definition"].includes(node.type)) return;
    const range = destinationRange(source, node);
    if (!range || typeof node.url !== "string") return;
    const [start, end] = range;
    const bracketed = source[start] === "<";
    const href = node.url;
    const next = resolveMirrorHref(href, fromRepoPath, kindOf);
    if (next === href) return;
    edits.push({ start, end, from: href, to: serializeDestination(next, bracketed) });
  });
  edits.sort((a, b) => b.start - a.start);
  let text = source;
  for (const edit of edits) text = `${text.slice(0, edit.start)}${edit.to}${text.slice(edit.end)}`;
  return { text, edits: edits.reverse() };
}
