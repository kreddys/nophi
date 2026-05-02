import { useSuspenseQuery } from "@tanstack/react-query"
import { createFileRoute } from "@tanstack/react-router"
import { Database } from "lucide-react"
import { Suspense } from "react"

import { DatabasesService } from "@/client"
import { DataTable } from "@/components/Common/DataTable"
import AddDatabase from "@/components/Databases/AddDatabase"
import { columns } from "@/components/Databases/columns"

function getDatabasesQueryOptions() {
  return {
    queryFn: () => DatabasesService.readDatabases({ skip: 0, limit: 100 }),
    queryKey: ["databases"],
  }
}

export const Route = createFileRoute("/_layout/databases")({
  component: Databases,
  head: () => ({ meta: [{ title: "Databases - NOPHI" }] }),
})

function DatabasesTableContent() {
  const { data } = useSuspenseQuery(getDatabasesQueryOptions())

  if (data.data.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center text-center py-12">
        <div className="rounded-full bg-muted p-4 mb-4">
          <Database className="h-8 w-8 text-muted-foreground" />
        </div>
        <h3 className="text-lg font-semibold">No databases registered</h3>
        <p className="text-muted-foreground">
          Add a target database to get started
        </p>
      </div>
    )
  }

  return <DataTable columns={columns} data={data.data} />
}

function Databases() {
  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">
            Target Databases
          </h1>
          <p className="text-muted-foreground">
            Register databases to query through the redaction pipeline
          </p>
        </div>
        <AddDatabase />
      </div>
      <Suspense
        fallback={
          <div className="text-muted-foreground text-sm">Loading...</div>
        }
      >
        <DatabasesTableContent />
      </Suspense>
    </div>
  )
}
