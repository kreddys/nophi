import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Plus } from "lucide-react"
import { useState } from "react"
import { useForm } from "react-hook-form"
import { z } from "zod"

import {
  DatabasesService,
  type RedactionRuleCreate,
  RulesService,
} from "@/client"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form"
import { Input } from "@/components/ui/input"
import { LoadingButton } from "@/components/ui/loading-button"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import useCustomToast from "@/hooks/useCustomToast"
import { handleError } from "@/utils"

const PHI_TYPES = [
  "NAME",
  "SSN",
  "DOB",
  "EMAIL",
  "PHONE",
  "ADDRESS",
  "CREDIT_CARD",
  "NPI",
  "MEMBER_ID",
  "CLAIM_ID",
  "TAX_ID",
  "ACCOUNT_NUMBER",
]

const formSchema = z.object({
  database_id: z.string().uuid("Select a database"),
  table_name: z.string().min(1, "Table name is required"),
  column_name: z.string().min(1, "Column name is required"),
  phi_type: z.string().min(1, "PHI type is required"),
})

type FormData = z.infer<typeof formSchema>

const AddRule = () => {
  const [isOpen, setIsOpen] = useState(false)
  const queryClient = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()

  const { data: dbs } = useQuery({
    queryKey: ["databases"],
    queryFn: () => DatabasesService.readDatabases({}),
    enabled: isOpen,
  })

  const form = useForm<FormData>({
    resolver: zodResolver(formSchema),
    defaultValues: {
      database_id: "",
      table_name: "",
      column_name: "",
      phi_type: "",
    },
  })

  const mutation = useMutation({
    mutationFn: (data: RedactionRuleCreate) =>
      RulesService.createRule({ requestBody: data }),
    onSuccess: () => {
      showSuccessToast("Rule created successfully")
      form.reset()
      setIsOpen(false)
    },
    onError: handleError.bind(showErrorToast),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["rules"] }),
  })

  return (
    <Dialog open={isOpen} onOpenChange={setIsOpen}>
      <DialogTrigger asChild>
        <Button className="my-4">
          <Plus className="mr-2" />
          Add Rule
        </Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Add Redaction Rule</DialogTitle>
          <DialogDescription>
            Define a column that contains PHI and should always be redacted.
          </DialogDescription>
        </DialogHeader>
        <Form {...form}>
          <form
            onSubmit={form.handleSubmit((d) =>
              mutation.mutate(d as RedactionRuleCreate),
            )}
          >
            <div className="grid gap-4 py-4">
              <FormField
                control={form.control}
                name="database_id"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>
                      Database <span className="text-destructive">*</span>
                    </FormLabel>
                    <Select onValueChange={field.onChange} value={field.value}>
                      <FormControl>
                        <SelectTrigger>
                          <SelectValue placeholder="Select database" />
                        </SelectTrigger>
                      </FormControl>
                      <SelectContent>
                        {dbs?.data.map((db) => (
                          <SelectItem key={db.id} value={db.id}>
                            {db.name}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                    <FormMessage />
                  </FormItem>
                )}
              />
              <div className="grid grid-cols-2 gap-4">
                <FormField
                  control={form.control}
                  name="table_name"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>
                        Table <span className="text-destructive">*</span>
                      </FormLabel>
                      <FormControl>
                        <Input placeholder="patients" {...field} />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
                <FormField
                  control={form.control}
                  name="column_name"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>
                        Column <span className="text-destructive">*</span>
                      </FormLabel>
                      <FormControl>
                        <Input placeholder="ssn" {...field} />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              </div>
              <FormField
                control={form.control}
                name="phi_type"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>
                      PHI Type <span className="text-destructive">*</span>
                    </FormLabel>
                    <Select onValueChange={field.onChange} value={field.value}>
                      <FormControl>
                        <SelectTrigger>
                          <SelectValue placeholder="Select PHI type" />
                        </SelectTrigger>
                      </FormControl>
                      <SelectContent>
                        {PHI_TYPES.map((t) => (
                          <SelectItem key={t} value={t}>
                            {t}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                    <FormMessage />
                  </FormItem>
                )}
              />
            </div>
            <DialogFooter>
              <DialogClose asChild>
                <Button variant="outline" disabled={mutation.isPending}>
                  Cancel
                </Button>
              </DialogClose>
              <LoadingButton type="submit" loading={mutation.isPending}>
                Save
              </LoadingButton>
            </DialogFooter>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  )
}

export default AddRule
