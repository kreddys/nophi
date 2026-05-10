import { useMutation, useQuery } from "@tanstack/react-query"
import { createFileRoute } from "@tanstack/react-router"
import { Play } from "lucide-react"
import { useState } from "react"
import { useForm } from "react-hook-form"

import { DatabasesService, type QueryRequest, QueryService } from "@/client"
import { Badge } from "@/components/ui/badge"
import { LoadingButton } from "@/components/ui/loading-button"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Textarea } from "@/components/ui/textarea"
import useCustomToast from "@/hooks/useCustomToast"

export const Route = createFileRoute("/_layout/query")({
  component: QueryPlayground,
  head: () => ({ meta: [{ title: "Query - NOPHI" }] }),
})

function QueryPlayground() {
  const { showErrorToast } = useCustomToast()
  const [result, setResult] = useState<{
    columns: string[]
    rows: Record<string, unknown>[]
    row_count: number
    redacted_count: number
  } | null>(null)

  const { data: dbs } = useQuery({
    queryKey: ["databases"],
    queryFn: () => DatabasesService.readDatabases({}),
  })

  const { register, handleSubmit, setValue, watch } = useForm<QueryRequest>({
    defaultValues: { sql: "SELECT * FROM ", max_rows: 100 },
  })

  const mutation = useMutation({
    mutationFn: (data: QueryRequest) =>
      QueryService.executeQuery({ requestBody: data }),
    onSuccess: (data) => setResult(data),
    onError: (err: { body?: { detail?: string } }) => {
      showErrorToast(err?.body?.detail ?? "Query failed")
    },
  })

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">SQL Query</h1>
        <p className="text-muted-foreground">
          Execute SELECT queries — all results are automatically redacted
        </p>
      </div>

      <form
        onSubmit={handleSubmit((d) => mutation.mutate(d))}
        className="flex flex-col gap-4"
      >
        <div className="flex items-center gap-4">
          <Select
            onValueChange={(v) =>
              setValue("database_id", v as unknown as string)
            }
          >
            <SelectTrigger className="w-64">
              <SelectValue placeholder="Select database" />
            </SelectTrigger>
            <SelectContent>
              {dbs?.data
                .filter((d) => d.is_active)
                .map((db) => (
                  <SelectItem key={db.id} value={db.id}>
                    {db.name}
                  </SelectItem>
                ))}
            </SelectContent>
          </Select>
          <span className="text-muted-foreground text-sm">Max rows:</span>
          <input
            type="number"
            className="w-20 rounded border px-2 py-1 text-sm bg-background"
            defaultValue={100}
            min={1}
            max={1000}
            {...register("max_rows", { valueAsNumber: true })}
          />
        </div>

        <Textarea
          className="font-mono text-sm min-h-32"
          placeholder="SELECT * FROM table_name WHERE ..."
          {...register("sql")}
        />

        <div className="flex items-center gap-3">
          <LoadingButton
            type="submit"
            loading={mutation.isPending}
            disabled={!watch("database_id")}
          >
            <Play className="mr-2 h-4 w-4" />
            Run Query
          </LoadingButton>
          {result && (
            <span className="text-sm text-muted-foreground">
              {result.row_count} rows
              {result.redacted_count > 0 && (
                <Badge variant="destructive" className="ml-2 text-xs">
                  {result.redacted_count} values redacted
                </Badge>
              )}
            </span>
          )}
        </div>
      </form>

      {result && result.rows.length > 0 && (
        <div className="overflow-x-auto rounded-md border">
          <table className="w-full text-sm">
            <thead className="bg-muted">
              <tr>
                {result.columns.map((col) => (
                  <th
                    key={col}
                    className="px-3 py-2 text-left font-medium text-muted-foreground whitespace-nowrap"
                  >
                    {col}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {result.rows.map((row, i) => (
                <tr key={i} className="border-t hover:bg-muted/50">
                  {result.columns.map((col) => {
                    const val = row[col]
                    const isRedacted = val === "[REDACTED]"
                    return (
                      <td
                        key={col}
                        className="px-3 py-2 whitespace-nowrap max-w-xs truncate"
                      >
                        {isRedacted ? (
                          <Badge
                            variant="outline"
                            className="text-xs text-destructive border-destructive/50"
                          >
                            REDACTED
                          </Badge>
                        ) : (
                          <span className="font-mono text-xs">
                            {String(val ?? "")}
                          </span>
                        )}
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {result && result.rows.length === 0 && (
        <p className="text-muted-foreground text-sm">Query returned no rows.</p>
      )}
    </div>
  )
}
