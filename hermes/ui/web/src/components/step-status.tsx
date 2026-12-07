import {
  CircleCheck,
  CircleDashed,
  CircleX,
  LoaderCircle,
  Minus,
  OctagonX,
  Square,
  Undo2,
  type LucideIcon,
} from "lucide-react"
import { cn } from "cn"

import { Badge } from "@/components/ui/badge"
import type { Step } from "@/lib/api"
import { linked } from "@/lib/linked"

// Status is always shown as an icon and a word, never by colour alone.
const STATUS: Record<string, { icon: LucideIcon; tone: string; spin?: boolean }> = {
  passed: { icon: CircleCheck, tone: "text-success" },
  passed_earlier: { icon: CircleCheck, tone: "text-success" },
  failed: { icon: CircleX, tone: "text-destructive" },
  undone: { icon: Undo2, tone: "text-warning" },
  stopped: { icon: Square, tone: "text-warning" },
  running: { icon: LoaderCircle, tone: "text-info", spin: true },
  not_run: { icon: CircleDashed, tone: "text-muted-foreground" },
  not_applicable: { icon: Minus, tone: "text-muted-foreground" },
}

export function StatusBadge({ status }: { status: string }) {
  const { icon: Icon, tone, spin } = STATUS[status] ?? { icon: CircleDashed, tone: "text-muted-foreground" }
  return (
    <Badge variant="outline" className={cn("font-normal", tone)}>
      <Icon data-icon="inline-start" className={cn(spin && "motion-safe:animate-spin")} aria-hidden />
      {status.replace("_", " ")}
    </Badge>
  )
}

function StepRow({ step, point, commitUrl }: { step: Step; point: boolean; commitUrl: string | null }) {
  return (
    <li
      className={cn(
        "flex flex-wrap items-start gap-x-3 gap-y-1 py-1.5 sm:grid sm:grid-cols-[8.5rem_5.5rem_minmax(0,10rem)_minmax(0,1fr)]",
        // The point of no return is named in text too, not only by the line.
        point && "mt-1 border-t-2 border-dashed border-destructive pt-2.5",
      )}
    >
      <span>
        <StatusBadge status={step.status} />
      </span>
      <span className="text-muted-foreground">{step.stage}</span>
      <span className="min-w-0 font-medium">
        {step.name}
        {point && (
          <span className="mt-1 flex items-center gap-1 text-xs font-normal text-destructive">
            <OctagonX className="size-3.5" aria-hidden /> point of no return
          </span>
        )}
      </span>
      <span className="min-w-0 basis-full font-mono text-xs break-words text-muted-foreground sm:basis-auto">
        {linked(step.summary, commitUrl)}
      </span>
    </li>
  )
}

export type StepItem = { kind: "group"; label: string; key: string } | { kind: "step"; step: Step; key: string; point?: boolean }

export function StepList({
  items,
  commitUrl,
  live = false,
}: {
  items: StepItem[]
  commitUrl: string | null
  live?: boolean
}) {
  return (
    <ol className="divide-y divide-border/60 text-sm" aria-live={live ? "polite" : undefined}>
      {items.map((item) =>
        item.kind === "group" ? (
          <li key={item.key} className="pt-4 pb-1 font-semibold first:pt-0">
            {item.label}
          </li>
        ) : (
          <StepRow key={item.key} step={item.step} point={Boolean(item.point)} commitUrl={commitUrl} />
        ),
      )}
    </ol>
  )
}
