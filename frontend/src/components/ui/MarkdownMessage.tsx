import type { ReactNode } from "react";

/**
 * Lightweight, XSS-safe Markdown renderer (pure React nodes, no dangerouslySetInnerHTML)
 * tailored for AI Copilot financial responses: headings, GFM tables, lists, rules,
 * blockquotes, fenced code blocks, bold/italic, and inline monospace code spans.
 */

function renderInline(text: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  // Match inline code, bold (**...**), or italic (*...*)
  const pattern = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*\n]+\*)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let key = 0;

  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    const token = match[0];
    if (token.startsWith("`") && token.endsWith("`")) {
      nodes.push(
        <code
          key={key++}
          className="rounded-md border border-line bg-surface/90 px-1.5 py-0.5 font-mono-code text-[0.82em] font-medium text-fg"
        >
          {token.slice(1, -1)}
        </code>,
      );
    } else if (token.startsWith("**") && token.endsWith("**")) {
      nodes.push(
        <strong key={key++} className="font-semibold text-fg">
          {renderInline(token.slice(2, -2))}
        </strong>,
      );
    } else if (token.startsWith("*") && token.endsWith("*")) {
      nodes.push(
        <em key={key++} className="italic text-fg/90">
          {token.slice(1, -1)}
        </em>,
      );
    }
    lastIndex = pattern.lastIndex;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

function isTableSeparator(line: string): boolean {
  const trimmed = line.trim();
  if (!trimmed.includes("|")) return false;
  const cells = trimmed
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((c) => c.trim());
  return cells.length > 0 && cells.every((c) => /^:?-{2,}:?$/.test(c));
}

function splitTableRow(line: string): string[] {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((c) => c.trim());
}

function looksNumericCell(cell: string): boolean {
  const cleaned = cell.replace(/[*`฿$₭,\s%+-]/g, "");
  return /^\d+(\.\d+)?(THB|USD|LAK)?$/i.test(cleaned);
}

export function MarkdownMessage({ content }: { content: string }) {
  const lines = content.replace(/\r\n/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let i = 0;
  let blockKey = 0;

  while (i < lines.length) {
    const line = lines[i] ?? "";
    const trimmed = line.trim();

    // Skip blank lines
    if (!trimmed) {
      i += 1;
      continue;
    }

    // Fenced code block
    if (trimmed.startsWith("```")) {
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !(lines[i] ?? "").trim().startsWith("```")) {
        codeLines.push(lines[i] ?? "");
        i += 1;
      }
      if (i < lines.length) i += 1; // skip closing fence
      blocks.push(
        <pre
          key={blockKey++}
          className="overflow-x-auto rounded-xl border border-line bg-surface p-3 font-mono-code text-xs text-fg scrollbar-subtle"
        >
          <code>{codeLines.join("\n")}</code>
        </pre>,
      );
      continue;
    }

    // Horizontal rule
    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      blocks.push(<hr key={blockKey++} className="my-2 border-line" />);
      i += 1;
      continue;
    }

    // Heading (# .. ####)
    const headingMatch = /^(#{1,4})\s+(.+)$/.exec(trimmed);
    if (headingMatch) {
      const level = headingMatch[1]!.length;
      const headingText = headingMatch[2]!;
      const sizeClass =
        level === 1
          ? "text-base font-bold text-fg pt-1"
          : level === 2
            ? "text-[15px] font-bold text-fg pt-1"
            : "text-sm font-semibold text-fg pt-0.5";
      blocks.push(
        <div key={blockKey++} className={sizeClass}>
          {renderInline(headingText)}
        </div>,
      );
      i += 1;
      continue;
    }

    // GFM Table (header row + separator row)
    const nextLine = lines[i + 1] ?? "";
    if (trimmed.includes("|") && isTableSeparator(nextLine)) {
      const headers = splitTableRow(line);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length) {
        const rowLine = lines[i] ?? "";
        if (!rowLine.trim() || !rowLine.includes("|")) break;
        rows.push(splitTableRow(rowLine));
        i += 1;
      }
      blocks.push(
        <div
          key={blockKey++}
          className="my-1.5 overflow-x-auto rounded-xl border border-line bg-surface/80 scrollbar-subtle"
        >
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-line bg-elevated/80">
                {headers.map((h, idx) => (
                  <th
                    key={idx}
                    className="px-3 py-2 font-semibold whitespace-nowrap text-muted"
                  >
                    {renderInline(h)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {rows.map((row, rIdx) => (
                <tr key={rIdx} className="transition-colors hover:bg-elevated/40">
                  {headers.map((_, cIdx) => {
                    const cell = row[cIdx] ?? "";
                    const numeric = looksNumericCell(cell);
                    return (
                      <td
                        key={cIdx}
                        className={`px-3 py-2 whitespace-nowrap text-fg ${
                          numeric ? "text-right font-semibold tabular-nums" : ""
                        }`}
                      >
                        {renderInline(cell)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }

    // Blockquote
    if (trimmed.startsWith(">")) {
      const quoteLines: string[] = [];
      while (i < lines.length && (lines[i] ?? "").trim().startsWith(">")) {
        quoteLines.push((lines[i] ?? "").trim().replace(/^>\s?/, ""));
        i += 1;
      }
      blocks.push(
        <blockquote
          key={blockKey++}
          className="border-l-2 border-ai/70 bg-surface/50 py-1.5 pl-3 text-xs text-muted"
        >
          {renderInline(quoteLines.join(" "))}
        </blockquote>,
      );
      continue;
    }

    // Unordered list (-, *, •)
    if (/^\s*[-*•]\s+/.test(line)) {
      const items: { indent: number; text: string }[] = [];
      while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i] ?? "")) {
        const raw = lines[i] ?? "";
        const m = /^(\s*)[-*•]\s+(.*)$/.exec(raw);
        if (m) {
          items.push({ indent: m[1]!.length, text: m[2]! });
        }
        i += 1;
      }
      blocks.push(
        <ul key={blockKey++} className="space-y-1 pl-4 text-sm">
          {items.map((item, idx) => (
            <li
              key={idx}
              className={`list-disc marker:text-muted ${item.indent >= 2 ? "ml-4 list-[circle]" : ""}`}
            >
              {renderInline(item.text)}
            </li>
          ))}
        </ul>,
      );
      continue;
    }

    // Ordered list (1. ...)
    if (/^\s*\d+\.\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i] ?? "")) {
        const raw = lines[i] ?? "";
        items.push(raw.replace(/^\s*\d+\.\s+/, ""));
        i += 1;
      }
      blocks.push(
        <ol key={blockKey++} className="list-decimal space-y-1 pl-5 text-sm marker:text-muted">
          {items.map((item, idx) => (
            <li key={idx}>{renderInline(item)}</li>
          ))}
        </ol>,
      );
      continue;
    }

    // Regular paragraph (consume consecutive plain lines)
    const paraLines: string[] = [];
    while (i < lines.length) {
      const cur = lines[i] ?? "";
      const curTrim = cur.trim();
      if (
        !curTrim ||
        curTrim.startsWith("```") ||
        curTrim.startsWith(">") ||
        /^(#{1,4})\s+/.test(curTrim) ||
        /^(-{3,}|\*{3,}|_{3,})$/.test(curTrim) ||
        /^\s*[-*•]\s+/.test(cur) ||
        /^\s*\d+\.\s+/.test(cur) ||
        (curTrim.includes("|") && isTableSeparator(lines[i + 1] ?? ""))
      ) {
        break;
      }
      paraLines.push(curTrim);
      i += 1;
    }
    blocks.push(
      <p key={blockKey++} className="leading-relaxed">
        {renderInline(paraLines.join(" "))}
      </p>,
    );
  }

  return <div className="space-y-2.5 text-sm leading-relaxed">{blocks}</div>;
}
