import type { ColumnDef } from "@tanstack/react-table"
import type { RedactionRulePublic } from "@/client"
import { Badge } from "@/components/ui/badge"
import { RuleActionsMenu } from "./RuleActionsMenu"

export const columns: ColumnDef<RedactionRulePublic>[] = [
  {
    accessorKey: "table_name",
    header: "Table",
    cell: ({ row }) => (
      <span className="font-mono text-sm">{row.original.table_name}</span>
    ),
  },
  {
    accessorKey: "column_name",
    header: "Column",
    cell: ({ row }) => (
      <span className="font-mono text-sm font-medium">
        {row.original.column_name}
      </span>
    ),
  },
  {
    accessorKey: "phi_type",
    header: "PHI Type",
    cell: ({ row }) => (
      <Badge variant="destructive" className="text-xs">
        {row.original.phi_type}
      </Badge>
    ),
  },
  {
    accessorKey: "is_active",
    header: "Status",
    cell: ({ row }) => (
      <Badge variant={row.original.is_active ? "default" : "secondary"}>
        {row.original.is_active ? "Active" : "Inactive"}
      </Badge>
    ),
  },
  {
    id: "actions",
    header: () => <span className="sr-only">Actions</span>,
    cell: ({ row }) => (
      <div className="flex justify-end">
        <RuleActionsMenu rule={row.original} />
      </div>
    ),
  },
]
