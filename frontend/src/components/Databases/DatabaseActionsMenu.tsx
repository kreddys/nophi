import { EllipsisVertical } from "lucide-react"
import { useState } from "react"

import type { TargetDatabasePublic } from "@/client"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import DeleteDatabase from "./DeleteDatabase"
import EditDatabase from "./EditDatabase"

export const DatabaseActionsMenu = ({ db }: { db: TargetDatabasePublic }) => {
  const [open, setOpen] = useState(false)

  return (
    <DropdownMenu open={open} onOpenChange={setOpen}>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon">
          <EllipsisVertical />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <EditDatabase db={db} onSuccess={() => setOpen(false)} />
        <DeleteDatabase id={db.id} onSuccess={() => setOpen(false)} />
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
