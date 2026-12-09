// The only place that talks to `hermes ui` (hermes/ui/server.py).

// The token comes from the URL `hermes ui` printed; every API call sends it.
// It is kept for this tab and taken out of the address bar, so it isn't shown or shared.
export const token =
  new URLSearchParams(location.search).get("token") || sessionStorage.getItem("hermes.token") || ""
sessionStorage.setItem("hermes.token", token)
if (location.search) history.replaceState(null, "", location.pathname + location.hash)

export type StepStatus =
  | "passed"
  | "passed_earlier"
  | "failed"
  | "undone"
  | "running"
  | "not_run"
  | "not_applicable"
  | "stopped"

export type Step = {
  component?: string
  name: string
  stage: string
  status: StepStatus
  summary: string
}

export type ComponentRow = {
  component: string
  current: string | null
  next: string | null
  commits: number
  skipped: unknown[]
}

export type Status = {
  repository: string
  repository_url: string | null
  commit_url: string | null
  head: string
  dirty: string[]
  identity: unknown
  read_only: boolean
  warnings: string[]
  components: ComponentRow[]
}

export type RunResult = {
  component: string
  outcome: string
  tag: string | null
  point_of_no_return: string | null
  steps: Step[]
  message: string
  warnings: string[]
  changelog: string | null
}

export type AllResult = {
  outcome: string
  message: string
  warnings: string[]
  runs: RunResult[]
}

export type HistoryRun = {
  id: string
  component: string
  tag: string | null
  status: string
  started: string
  passed: string[]
}

async function call<T>(method: string, path: string, body?: object): Promise<T> {
  const response = await fetch(path, {
    method,
    headers: { "X-Hermes-Token": token, ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  })
  const data = await response.json()
  if (!response.ok) throw new Error(data.error || response.statusText)
  return data as T
}

export type RunBody = { component?: string; all?: true; dry_run?: true }

export const api = {
  status: () => call<Status>("GET", "/api/status"),
  preview: (component: string) => call<RunResult>("POST", "/api/preview", { component }),
  previewAll: () => call<AllResult>("POST", "/api/preview", { all: true }),
  start: (body: RunBody) => call<{ id: string }>("POST", "/api/runs", body),
  retry: (id: string) => call<{ id: string }>("POST", `/api/runs/${encodeURIComponent(id)}/retry`, {}),
  history: () => call<{ runs: HistoryRun[] }>("GET", "/api/runs"),
  // EventSource can't send a header, so the stream takes the token in its URL.
  events: (id: string) =>
    new EventSource(`/api/runs/${encodeURIComponent(id)}/events?token=${encodeURIComponent(token)}`),
}
