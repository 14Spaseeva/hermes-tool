import { useCallback, useEffect, useRef, useState, type ReactNode } from "react"
import {
  BookOpen,
  CircleCheck,
  CircleX,
  Eye,
  FlaskConical,
  LoaderCircle,
  OctagonX,
  Rocket,
  RotateCcw,
  TriangleAlert,
  X,
} from "lucide-react"

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Label } from "@/components/ui/label"
import { Skeleton } from "@/components/ui/skeleton"
import { Switch } from "@/components/ui/switch"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { StatusBadge, StepList, type StepItem } from "@/components/step-status"
import {
  api,
  type AllResult,
  type HistoryRun,
  type RunBody,
  type RunResult,
  type Status,
  type Step,
} from "@/lib/api"
import { linked } from "@/lib/linked"

type Preview =
  | { kind: "one"; component: string; result?: RunResult; error?: string }
  | { kind: "all"; result?: AllResult; error?: string }

type DoneResult = {
  outcome: string
  message: string
  warnings: string[]
  runs?: { component: string; outcome: string; message?: string }[]
}

type Run = {
  id: string
  component: string // "all" for Release all
  dry: boolean
  items: StepItem[]
  result?: DoneResult
  lost?: boolean
}

type Tab = "dashboard" | "history"

// hermes's own documentation.
// TODO: point both at `main` once rr/adr-0009-release-ui is merged; until then `main` has no
// pipeline docs and no docs/examples/pipeline.toml.
const DOCS_BRANCH = "rr/adr-0009-release-ui"
const DOCS_URL = `https://github.com/14Spaseeva/hermes-tool/tree/${DOCS_BRANCH}#readme`
const CONFIG_URL = `https://github.com/14Spaseeva/hermes-tool/blob/${DOCS_BRANCH}/docs/examples/pipeline.toml`

function DocLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex items-center gap-1 text-sm text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
    >
      <BookOpen className="size-4" aria-hidden />
      {children}
      <span className="sr-only">(opens in a new tab)</span>
    </a>
  )
}

const tabFromHash = (): Tab => (location.hash === "#history" ? "history" : "dashboard")
const message = (error: unknown) => (error instanceof Error ? error.message : String(error))

function blocker(status: Status | null, busy: boolean): string | null {
  if (!status) return "loading"
  if (status.read_only) return "this server is read-only: previews only"
  if (status.dirty.length) return `uncommitted changes in ${status.dirty.join(", ")}`
  if (!status.identity) return "git has no committer identity"
  if (busy) return "a release is running"
  return null
}

type Action = {
  label: string
  onClick: () => void
  disabled: boolean
  title?: string
  real: boolean
}

function ActionButton({ action }: { action: Action }) {
  const Icon = action.real ? Rocket : FlaskConical
  return (
    <Button
      variant={action.real ? "default" : "outline"}
      disabled={action.disabled}
      title={action.title}
      onClick={action.onClick}
    >
      <Icon data-icon="inline-start" aria-hidden />
      {action.label}
    </Button>
  )
}

export default function App() {
  const [status, setStatus] = useState<Status | null>(null)
  const [statusError, setStatusError] = useState<string | null>(null)
  const [errors, setErrors] = useState<string[]>([])
  // "Dry run" (on by default) runs every step in preview mode, live, and changes nothing; it is
  // allowed whatever blocks a real release, and shows where that release would stop.
  const [dryRun, setDryRun] = useState(() => localStorage.getItem("hermes.dryRun") !== "false")
  const [busy, setBusy] = useState(false)
  const [tab, setTab] = useState<Tab>(tabFromHash)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [run, setRun] = useState<Run | null>(null)
  const [historyRuns, setHistoryRuns] = useState<HistoryRun[] | null>(null)
  const previewRequest = useRef(0)
  const stream = useRef<EventSource | null>(null)

  const commitUrl = status?.commit_url ?? null
  const fail = (error: unknown) => setErrors((list) => [...list, message(error)])

  const loadStatus = useCallback(async () => {
    try {
      setStatus(await api.status())
      setStatusError(null)
      setErrors([])
    } catch (error) {
      setStatusError(message(error))
    }
  }, [])

  const loadHistory = useCallback(async () => {
    try {
      setHistoryRuns((await api.history()).runs)
    } catch (error) {
      setErrors((list) => [...list, message(error)])
    }
  }, [])

  useEffect(() => {
    loadStatus()
  }, [loadStatus])

  useEffect(() => {
    if (tab === "history") loadHistory()
  }, [tab, loadHistory])

  useEffect(() => {
    const onHash = () => setTab(tabFromHash())
    addEventListener("hashchange", onHash)
    return () => removeEventListener("hashchange", onHash)
  }, [])

  useEffect(() => () => stream.current?.close(), [])

  function changeTab(value: Tab) {
    setTab(value)
    history.replaceState(null, "", value === "history" ? "#history" : location.pathname)
  }

  function changeDryRun(checked: boolean) {
    setDryRun(checked)
    localStorage.setItem("hermes.dryRun", String(checked))
  }

  function follow(id: string, component: string, dry: boolean) {
    stream.current?.close()
    // A started run replaces any preview, including one still loading.
    previewRequest.current++
    setPreview(null)
    setBusy(true)
    setRun({ id, component, dry, items: [] })
    loadStatus()
    const events = api.events(id)
    stream.current = events
    const update = (change: (items: StepItem[]) => StepItem[]) =>
      setRun((current) => (current && current.id === id ? { ...current, items: change(current.items) } : current))
    // After a reconnect the server sends every event again, so rows are replaced, not repeated.
    events.addEventListener("component", (event) => {
      const name: string = JSON.parse(event.data).component
      const key = `group/${name}`
      update((items) => (items.some((i) => i.key === key) ? items : [...items, { kind: "group", label: name, key }]))
    })
    events.addEventListener("step", (event) => {
      const step: Step = JSON.parse(event.data)
      const key = `${step.component || ""}/${step.name}`
      const item: StepItem = { kind: "step", step, key }
      update((items) =>
        items.some((i) => i.key === key) ? items.map((i) => (i.key === key ? item : i)) : [...items, item],
      )
    })
    events.addEventListener("done", (event) => {
      events.close()
      const result: DoneResult = JSON.parse(event.data)
      setBusy(false)
      setRun((current) => (current && current.id === id ? { ...current, result } : current))
      loadStatus()
    })
    events.onerror = () => {
      if (events.readyState === EventSource.CLOSED) {
        setRun((current) => (current && current.id === id ? { ...current, lost: true } : current))
      }
    }
  }

  async function start(body: RunBody, component: string, dry: boolean) {
    try {
      const started = await api.start(body)
      follow(started.id, component, dry)
    } catch (error) {
      fail(error)
    }
  }

  async function retry(current: Run) {
    try {
      const started = await api.retry(current.id)
      follow(started.id, current.component, current.dry)
    } catch (error) {
      fail(error)
    }
  }

  // A real Release always opens the preview first; the run starts only from the preview's own
  // button (a second click), after the steps and the point of no return have been shown.
  async function openPreview(component: string | null) {
    const request = ++previewRequest.current
    const done = (next: Preview) => {
      if (request === previewRequest.current) setPreview(next)
    }
    if (component === null) {
      setPreview({ kind: "all" })
      try {
        done({ kind: "all", result: await api.previewAll() })
      } catch (error) {
        done({ kind: "all", error: message(error) })
      }
    } else {
      setPreview({ kind: "one", component })
      try {
        done({ kind: "one", component, result: await api.preview(component) })
      } catch (error) {
        done({ kind: "one", component, error: message(error) })
      }
    }
  }

  // From the table: a dry run starts at once; a real release opens the preview.
  function releaseAction(component: string | null, label: string): Action {
    const why = dryRun ? (busy ? "a release is running" : null) : blocker(status, busy)
    const body: RunBody = component ? { component } : { all: true }
    return {
      label: dryRun ? label.replace(/^Release/, "Dry run") : label,
      real: !dryRun,
      disabled: Boolean(why),
      title: why ?? undefined,
      onClick: () =>
        dryRun ? start({ ...body, dry_run: true }, component ?? "all", true) : openPreview(component),
    }
  }

  const why = blocker(status, busy)
  const ready = status?.components.filter((c) => c.next).length ?? 0
  const repoName = status
    ? status.repository_url
      ? new URL(status.repository_url).pathname.replace(/^\/+/, "")
      : status.repository
    : null

  const banners: { tone: "bad" | "warn"; text: string }[] = []
  if (statusError) banners.push({ tone: "bad", text: statusError })
  else if (status?.read_only)
    banners.push({ tone: "warn", text: "Read-only server: you can preview releases, not start them." })
  else if (status && why && !busy) banners.push({ tone: "bad", text: `Releases are disabled: ${why}.` })
  for (const text of errors) banners.push({ tone: "bad", text })

  return (
    <div className="min-h-svh">
      <header className="border-b bg-muted/40">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
          <h1 className="text-base font-semibold tracking-tight">hermes</h1>
          <p className="min-w-0 text-sm [overflow-wrap:anywhere] text-muted-foreground">
            {status ? (
              <>
                repo{" "}
                {status.repository_url ? (
                  <a
                    href={status.repository_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="font-medium text-foreground underline-offset-4 hover:underline"
                  >
                    {repoName}
                  </a>
                ) : (
                  <span className="font-medium text-foreground">{repoName}</span>
                )}{" "}
                · HEAD{" "}
                <span className="font-mono font-medium text-foreground">{linked(status.head, commitUrl)}</span> ·
                tree <span className="font-medium text-foreground">{status.dirty.length ? "dirty" : "clean"}</span>
              </>
            ) : statusError ? null : (
              "loading…"
            )}
          </p>
          <div className="ml-auto flex items-center gap-5">
            <DocLink href={DOCS_URL}>Docs</DocLink>
            <div
              className="flex items-center gap-2"
              title="Run every step in preview mode: nothing is written, tagged or pushed"
            >
              <Switch id="dry-run" checked={dryRun} onCheckedChange={changeDryRun} />
              <Label htmlFor="dry-run">Dry run</Label>
            </div>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl space-y-6 px-4 py-6">
        {banners.length > 0 && (
          <div className="space-y-2">
            {banners.map((b, i) => (
              <Alert key={i} variant={b.tone === "bad" ? "destructive" : "default"}>
                {b.tone === "bad" ? <CircleX aria-hidden /> : <TriangleAlert className="text-warning" aria-hidden />}
                <AlertTitle>{b.text}</AlertTitle>
              </Alert>
            ))}
          </div>
        )}

        <Tabs value={tab} onValueChange={(value) => changeTab(value as Tab)}>
          <TabsList>
            <TabsTrigger value="dashboard">Components</TabsTrigger>
            <TabsTrigger value="history">History</TabsTrigger>
          </TabsList>

          <TabsContent value="dashboard" className="min-w-0 space-y-6 pt-2">
            <ComponentsCard
              status={status}
              ready={ready}
              commitUrl={commitUrl}
              onPreview={openPreview}
              releaseAction={releaseAction}
            />
            {preview && (
              <PreviewCard
                preview={preview}
                dryRun={dryRun}
                busy={busy}
                blocked={why}
                commitUrl={commitUrl}
                onClose={() => {
                  previewRequest.current++
                  setPreview(null)
                }}
                onStart={start}
              />
            )}
            {run && (
              <RunCard
                run={run}
                commitUrl={commitUrl}
                retryDisabled={Boolean(status?.read_only && !run.dry) || busy}
                onRetry={() => retry(run)}
              />
            )}
          </TabsContent>

          <TabsContent value="history" className="min-w-0 pt-2">
            <HistoryCard runs={historyRuns} />
          </TabsContent>
        </Tabs>
      </main>
    </div>
  )
}

function ComponentsCard({
  status,
  ready,
  commitUrl,
  onPreview,
  releaseAction,
}: {
  status: Status | null
  ready: number
  commitUrl: string | null
  onPreview: (component: string | null) => void
  releaseAction: (component: string | null, label: string) => Action
}) {
  const all = releaseAction(null, `Release all (${ready})`)
  if (!ready) {
    all.disabled = true
    all.title = "nothing to release"
  }
  return (
    <Card>
      {/* On narrow screens the buttons go under the title, so the card never outgrows the page. */}
      <CardHeader className="max-sm:grid-cols-1!">
        <CardTitle>Components</CardTitle>
        <CardDescription>The next version of each component, from its commits since the last release.</CardDescription>
        <CardAction className="flex flex-wrap gap-2 max-sm:col-start-1! max-sm:row-span-1! max-sm:row-start-3! max-sm:mt-2 max-sm:justify-self-start! sm:justify-end">
          {ready > 0 && (
            <Button variant="outline" onClick={() => onPreview(null)}>
              <Eye data-icon="inline-start" aria-hidden />
              Preview all
            </Button>
          )}
          <ActionButton action={all} />
        </CardAction>
      </CardHeader>
      <CardContent className="space-y-3">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead scope="col">Component</TableHead>
              <TableHead scope="col">Current</TableHead>
              <TableHead scope="col">Next</TableHead>
              <TableHead scope="col">Commits</TableHead>
              <TableHead scope="col">
                <span className="sr-only">Actions</span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {status === null ? (
              [0, 1, 2].map((i) => (
                <TableRow key={i}>
                  {[0, 1, 2, 3, 4].map((j) => (
                    <TableCell key={j}>
                      <Skeleton className="h-4 w-full max-w-24" />
                    </TableCell>
                  ))}
                </TableRow>
              ))
            ) : status.components.length === 0 ? (
              <TableRow>
                <TableCell colSpan={5} className="text-muted-foreground">
                  No components: there are no directories under components/ at HEAD.
                </TableCell>
              </TableRow>
            ) : (
              status.components.map((c) => (
                <TableRow key={c.component}>
                  <TableCell className="font-medium">{c.component}</TableCell>
                  <TableCell className="font-mono">{c.current ?? "—"}</TableCell>
                  <TableCell className="font-mono">{c.next ?? "—"}</TableCell>
                  <TableCell>
                    {c.commits}
                    {c.skipped.length > 0 && (
                      <span
                        className="ml-1 text-warning"
                        title={`${c.skipped.length} commit(s) skipped: not Conventional Commits`}
                      >
                        ({c.skipped.length} skipped)
                      </span>
                    )}
                  </TableCell>
                  <TableCell className="text-right">
                    {c.next ? (
                      <div className="flex justify-end gap-2">
                        <Button variant="outline" onClick={() => onPreview(c.component)}>
                          <Eye data-icon="inline-start" aria-hidden />
                          Preview
                        </Button>
                        <ActionButton action={releaseAction(c.component, `Release ${c.component} ${c.next}`)} />
                      </div>
                    ) : (
                      <span className="text-muted-foreground">nothing to release</span>
                    )}
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
        {status && status.warnings.length > 0 && (
          <ul className="space-y-1 text-sm [overflow-wrap:anywhere] text-muted-foreground">
            {status.warnings.map((w, i) => (
              <li key={i} className="flex gap-2">
                <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-label="warning" />
                <span>{linked(w, commitUrl)}</span>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  )
}

function PreviewCard({
  preview,
  dryRun,
  busy,
  blocked,
  commitUrl,
  onClose,
  onStart,
}: {
  preview: Preview
  dryRun: boolean
  busy: boolean
  blocked: string | null
  commitUrl: string | null
  onClose: () => void
  onStart: (body: RunBody, component: string, dry: boolean) => void
}) {
  const loading = !preview.result && !preview.error
  let title: string
  let changelog: ReactNode = null
  let items: StepItem[] = []
  let result: ReactNode = preview.error ?? null
  let ok = false
  let points: string[] = []
  let label: string
  let body: RunBody
  let component: string

  if (preview.kind === "one") {
    const r = preview.result
    component = preview.component
    body = { component }
    title = r?.tag ? `Release ${r.tag}` : `Preview: ${component}`
    label = r?.tag ? `Release ${r.tag}` : "Release"
    if (r) {
      changelog = linked(r.changelog ?? `(no changelog: ${r.message})`, commitUrl)
      items = r.steps.map((s) => ({ kind: "step", step: s, key: s.name, point: s.name === r.point_of_no_return }))
      result = linked(r.message, commitUrl)
      ok = r.outcome === "would_create"
      if (r.point_of_no_return) points = [r.point_of_no_return]
    }
  } else {
    const r = preview.result
    component = "all"
    body = { all: true }
    title = "Preview: all components"
    label = "Release all"
    if (r) {
      changelog = linked(r.runs.map((run) => run.changelog).filter(Boolean).join("\n") || "(nothing to release)", commitUrl)
      for (const run of r.runs) {
        items.push({ kind: "group", label: `${run.component} · ${run.message}`, key: `group/${run.component}` })
        if (run.outcome === "would_create") {
          items.push(
            ...run.steps.map((s): StepItem => ({
              kind: "step",
              step: s,
              key: `${run.component}/${s.name}`,
              point: s.name === run.point_of_no_return,
            })),
          )
        }
      }
      result = r.message
      ok = r.outcome === "passed" && r.runs.some((run) => run.outcome === "would_create")
      points = [
        ...new Set(
          r.runs
            .filter((run) => run.outcome === "would_create" && run.point_of_no_return)
            .map((run) => run.point_of_no_return as string),
        ),
      ]
    }
  }

  const failed = !loading && !ok
  const action: Action = dryRun
    ? {
        label: label.replace(/^Release/, "Dry run"),
        real: false,
        disabled: loading || busy,
        title: busy ? "a release is running" : undefined,
        onClick: () => onStart({ ...body, dry_run: true }, component, true),
      }
    : {
        label,
        real: true,
        disabled: loading || Boolean(blocked) || failed,
        title: blocked ?? (failed && preview.result ? preview.result.message : undefined),
        onClick: () => onStart(body, component, false),
      }
  const warning =
    !dryRun && ok && points.length
      ? preview.kind === "all"
        ? `Can't be undone once "${points.join('", "')}" has run, in each component.`
        : `Can't be undone once "${points[0]}" has run.`
      : null

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-lg">{title}</CardTitle>
        <CardDescription>
          Every step in preview mode: nothing has been written, tagged or pushed.
        </CardDescription>
        <CardAction>
          <Button variant="ghost" size="icon" aria-label="Close preview" title="Close preview" onClick={onClose}>
            <X aria-hidden />
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent className="space-y-6">
        <div className="grid gap-6 lg:grid-cols-2">
          <section className="min-w-0 space-y-2">
            <h3 className="text-sm font-medium text-muted-foreground">Changelog</h3>
            {loading ? (
              <Skeleton className="h-32 w-full" />
            ) : (
              <pre className="max-h-96 overflow-auto rounded-lg border bg-muted/40 p-3 font-mono text-xs whitespace-pre-wrap">
                {changelog}
              </pre>
            )}
          </section>
          <section className="min-w-0 space-y-2">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h3 className="text-sm font-medium text-muted-foreground">Pipeline (dry run)</h3>
              <DocLink href={CONFIG_URL}>How to configure</DocLink>
            </div>
            {loading ? (
              <div className="space-y-2">
                {[0, 1, 2, 3].map((i) => (
                  <Skeleton key={i} className="h-6 w-full" />
                ))}
              </div>
            ) : (
              <StepList items={items} commitUrl={commitUrl} />
            )}
            {result && <p className="pt-2 text-sm font-medium [overflow-wrap:anywhere]">{result}</p>}
          </section>
        </div>
        <div className="flex flex-wrap items-center justify-end gap-3 border-t pt-4">
          {warning && (
            <p className="flex items-center gap-1.5 text-sm text-destructive">
              <OctagonX className="size-4" aria-hidden />
              {warning}
            </p>
          )}
          <ActionButton action={action} />
        </div>
      </CardContent>
    </Card>
  )
}

function RunCard({
  run,
  commitUrl,
  retryDisabled,
  onRetry,
}: {
  run: Run
  commitUrl: string | null
  retryDisabled: boolean
  onRetry: () => void
}) {
  const failed = run.result?.outcome === "failed"
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-lg">
          {run.dry ? "Dry run" : "Release"} {run.component === "all" ? "all components" : run.component}
        </CardTitle>
        <CardDescription className="font-mono text-xs">run {run.id}</CardDescription>
        {failed && (
          <CardAction>
            <Button variant="outline" disabled={retryDisabled} onClick={onRetry}>
              <RotateCcw data-icon="inline-start" aria-hidden />
              Retry
            </Button>
          </CardAction>
        )}
      </CardHeader>
      <CardContent className="space-y-4">
        <StepList items={run.items} commitUrl={commitUrl} live />
        <div className="border-t pt-4 text-sm" aria-live="polite">
          {run.result ? (
            <div className="space-y-1 [overflow-wrap:anywhere]">
              <p className={`flex items-start gap-2 font-medium ${failed ? "text-destructive" : "text-success"}`}>
                {failed ? (
                  <CircleX className="mt-0.5 size-4 shrink-0" aria-hidden />
                ) : (
                  <CircleCheck className="mt-0.5 size-4 shrink-0" aria-hidden />
                )}
                <span>{linked(run.result.message, commitUrl)}</span>
              </p>
              {run.component === "all" &&
                run.result.runs?.map((r) => (
                  <p key={r.component} className={r.outcome === "failed" ? "text-destructive" : "text-muted-foreground"}>
                    {r.component}: {r.message ?? r.outcome}
                  </p>
                ))}
              {run.result.warnings.map((w, i) => (
                <p key={i} className="flex items-start gap-2 text-muted-foreground">
                  <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-label="warning" />
                  <span>{w}</span>
                </p>
              ))}
            </div>
          ) : run.lost ? (
            <Alert variant="destructive">
              <CircleX aria-hidden />
              <AlertTitle>Lost the connection to hermes</AlertTitle>
              <AlertDescription>
                The run may still be going. Check that hermes ui is running, then reload the page and open History.
              </AlertDescription>
            </Alert>
          ) : (
            <p className="flex items-center gap-2 text-muted-foreground">
              <LoaderCircle className="size-4 motion-safe:animate-spin" aria-hidden />
              Running…
            </p>
          )}
        </div>
      </CardContent>
    </Card>
  )
}

function HistoryCard({ runs }: { runs: HistoryRun[] | null }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>History</CardTitle>
        <CardDescription>Releases run from hermes in this repository, newest first.</CardDescription>
      </CardHeader>
      <CardContent>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead scope="col">Started</TableHead>
              <TableHead scope="col">Component</TableHead>
              <TableHead scope="col">Tag</TableHead>
              <TableHead scope="col">Status</TableHead>
              <TableHead scope="col">Steps passed</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {runs === null ? (
              [0, 1].map((i) => (
                <TableRow key={i}>
                  {[0, 1, 2, 3, 4].map((j) => (
                    <TableCell key={j}>
                      <Skeleton className="h-4 w-full max-w-24" />
                    </TableCell>
                  ))}
                </TableRow>
              ))
            ) : runs.length === 0 ? (
              <TableRow>
                <TableCell colSpan={5} className="text-muted-foreground">
                  No releases run from hermes yet.
                </TableCell>
              </TableRow>
            ) : (
              runs.map((r) => (
                <TableRow key={r.id}>
                  <TableCell className="font-mono text-xs">{r.started}</TableCell>
                  <TableCell className="font-medium">{r.component}</TableCell>
                  <TableCell className="font-mono">{r.tag ?? "—"}</TableCell>
                  <TableCell>
                    <StatusBadge status={r.status} />
                  </TableCell>
                  <TableCell className="whitespace-normal text-muted-foreground">{r.passed.join(", ")}</TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  )
}
