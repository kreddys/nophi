import type { ColumnDef } from "@tanstack/react-table"
import type { TargetDatabasePublic } from "@/client"
import { Badge } from "@/components/ui/badge"
import { DatabaseActionsMenu } from "./DatabaseActionsMenu"

export const columns: ColumnDef<TargetDatabasePublic>[] = [
  {
    accessorKey: "name",
    header: "Name",
    cell: ({ row }) => <span className="font-medium">{row.original.name}</span>,
  },
  {
    accessorKey: "db_type",
    header: "Type",
    cell: ({ row }) => (
      <Badge variant="outline" className="uppercase text-xs">
        {row.original.db_type}
      </Badge>
    ),
  },
  {
    accessorKey: "host",
    header: "Host",
    cell: ({ row }) => (
      <span className="font-mono text-sm text-muted-foreground">
        {row.original.host}:{row.original.port}
      </span>
    ),
  },
  {
    accessorKey: "database_name",
    header: "Database",
    cell: ({ row }) => (
      <span className="font-mono text-sm">{row.original.database_name}</span>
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
        <DatabaseActionsMenu db={row.original} />
      </div>
    ),
  },
]
