import type { ReactNode } from "react"

// Commit hashes in any text the page shows become links to the commit's page, when the
// repository has one. A hash has both letters and digits, so versions and numbers stay text.
const HASH = /\b(?=[0-9a-f]*[a-f])(?=[0-9a-f]*[0-9])[0-9a-f]{7,40}\b/g

// Git data is untrusted: it is only ever rendered as React text, which escapes it.
export function linked(text: string | null | undefined, commitUrl: string | null | undefined): ReactNode[] {
  if (!text) return [text ?? ""]
  if (!commitUrl) return [text]
  const parts: ReactNode[] = []
  let last = 0
  for (const match of text.matchAll(HASH)) {
    parts.push(text.slice(last, match.index))
    parts.push(
      <a
        key={match.index}
        href={commitUrl.replace("{hash}", match[0])}
        target="_blank"
        rel="noopener noreferrer"
        className="font-mono text-info underline-offset-4 hover:underline"
      >
        {match[0]}
      </a>,
    )
    last = match.index + match[0].length
  }
  parts.push(text.slice(last))
  return parts
}
