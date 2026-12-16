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
  let from;
  let pattern;
  if (node.type === "definition") {
    from = start;
    pattern = /^\[(?:[^\]\\]|\\.)*\]:[ \t]*\n?[ \t]*(<[^>\n]*>|[^\s<>]+)/;
  } else if (node.type === "image") {
    from = start;
    pattern =
      /^!\[(?:[^\]\\]|\\.)*\]\([ \t]*\n?[ \t]*(<[^>\n]*>|[^\s()<>]*(?:\([^\s()]*\)[^\s()<>]*)*)/;
  } else {
    // A link's text can hold brackets, so start right after its last child.
    const last = node.children?.at(-1)?.position?.end?.offset;
    from = last ?? start + 1;
    pattern = /^\]\([ \t]*\n?[ \t]*(<[^>\n]*>|[^\s()<>]*(?:\([^\s()]*\)[^\s()<>]*)*)/;
  }
  const match = pattern.exec(source.slice(from, end));
  if (!match?.[1]) return null;
  const offset = from + match.index + match[0].length - match[1].length;
  return [offset, offset + match[1].length];
}

/**
 * Rewrite the link destinations of `source` (the Markdown file at the
 * repository path `fromRepoPath`) for its mirror. Inline links, images and
 * reference definitions are rewritten; autolinks and bare URLs are already
 * absolute. Returns the rewritten text and the destinations it changed.
 */
export function mirrorMarkdown(source, fromRepoPath, kindOf) {
  const tree = parser.parse(source);
  /** @type {{ start: number, end: number, from: string, to: string }[]} */
  const edits = [];
  visit(tree, (node) => {
    if (!["link", "image", "definition"].includes(node.type)) return;
    const range = destinationRange(source, node);
    if (!range) return;
    const [start, end] = range;
    const raw = source.slice(start, end);
    const bracketed = raw.startsWith("<") && raw.endsWith(">");
    const href = bracketed ? raw.slice(1, -1) : raw;
    const next = resolveMirrorHref(href, fromRepoPath, kindOf);
    if (next === href) return;
    edits.push({ start, end, from: href, to: bracketed ? `<${next}>` : next });
  });
  edits.sort((a, b) => b.start - a.start);
  let text = source;
  for (const edit of edits) text = `${text.slice(0, edit.start)}${edit.to}${text.slice(edit.end)}`;
  return { text, edits: edits.reverse() };
}
