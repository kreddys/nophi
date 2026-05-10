import { useSuspenseQuery } from "@tanstack/react-query"
import { createFileRoute } from "@tanstack/react-router"
import { ShieldCheck } from "lucide-react"
import { Suspense } from "react"

import { RulesService } from "@/client"
import { DataTable } from "@/components/Common/DataTable"
import AddRule from "@/components/Rules/AddRule"
import { columns } from "@/components/Rules/columns"

function getRulesQueryOptions() {
  return {
    queryFn: () => RulesService.readRules({ skip: 0, limit: 100 }),
    queryKey: ["rules"],
  }
}

export const Route = createFileRoute("/_layout/rules")({
  component: Rules,
  head: () => ({ meta: [{ title: "Redaction Rules - NOPHI" }] }),
})

function RulesTableContent() {
  const { data } = useSuspenseQuery(getRulesQueryOptions())

  if (data.data.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center text-center py-12">
        <div className="rounded-full bg-muted p-4 mb-4">
          <ShieldCheck className="h-8 w-8 text-muted-foreground" />
        </div>
        <h3 className="text-lg font-semibold">No redaction rules defined</h3>
        <p className="text-muted-foreground">
          Add rules to mark PHI columns for automatic redaction
        </p>
      </div>
    )
  }

  return <DataTable columns={columns} data={data.data} />
}

function Rules() {
  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Redaction Rules</h1>
          <p className="text-muted-foreground">
            Define which columns contain PHI and must always be redacted
          </p>
        </div>
        <AddRule />
      </div>
      <Suspense
        fallback={
          <div className="text-muted-foreground text-sm">Loading...</div>
        }
      >
        <RulesTableContent />
      </Suspense>
    </div>
  )
}
