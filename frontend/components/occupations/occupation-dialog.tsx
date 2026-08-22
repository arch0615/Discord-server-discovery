"use client";

import { useState } from "react";

import { describeError } from "@/components/common/error-state";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useCreateOccupation, useUpdateOccupation } from "@/lib/api/hooks";
import type { Occupation } from "@/lib/api/types";

interface OccupationDialogProps {
  readonly open: boolean;
  readonly onOpenChange: (open: boolean) => void;
  /** Present when editing; absent when creating. */
  readonly occupation?: Occupation;
}

/**
 * Create or edit an occupation (use cases UC-03, UC-04).
 *
 * The form is a separate component mounted under a key derived from what is
 * being edited, so opening the dialog gives it fresh state. Synchronising state
 * from props in an effect would be the alternative, and it reliably produces
 * the bug where the previous row's values flash before the new ones arrive.
 */
export function OccupationDialog({
  open,
  onOpenChange,
  occupation,
}: OccupationDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        {open ? (
          <OccupationForm
            key={occupation?.id ?? "new"}
            occupation={occupation}
            onDone={() => onOpenChange(false)}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}

function OccupationForm({
  occupation,
  onDone,
}: {
  readonly occupation?: Occupation;
  readonly onDone: () => void;
}) {
  const isEdit = occupation !== undefined;
  const [name, setName] = useState(occupation?.name ?? "");
  const [category, setCategory] = useState(occupation?.category ?? "");
  const [description, setDescription] = useState(occupation?.description ?? "");

  const create = useCreateOccupation();
  const update = useUpdateOccupation();
  const mutation = isEdit ? update : create;

  return (
    <>
      <DialogHeader>
        <DialogTitle>{isEdit ? "Edit occupation" : "Add occupation"}</DialogTitle>
        <DialogDescription>
          Occupations are the discovery targets. Keywords attached to one drive the
          queries the engine generates.
        </DialogDescription>
      </DialogHeader>

      <form
        id="occupation-form"
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          const payload = {
            name: name.trim(),
            category: category.trim(),
            description: description.trim() || null,
          };

          if (isEdit) {
            update.mutate({ id: occupation.id, ...payload }, { onSuccess: onDone });
          } else {
            create.mutate(payload, { onSuccess: onDone });
          }
        }}
      >
        <div className="space-y-1.5">
          <label htmlFor="occupation-name" className="block text-table font-medium">
            Name
          </label>
          <Input
            id="occupation-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="Warehouse Worker"
            maxLength={120}
            autoFocus
          />
        </div>

        <div className="space-y-1.5">
          <label htmlFor="occupation-category" className="block text-table font-medium">
            Category
          </label>
          <Input
            id="occupation-category"
            value={category}
            onChange={(event) => setCategory(event.target.value)}
            placeholder="Logistics"
            maxLength={80}
          />
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor="occupation-description"
            className="block text-table font-medium"
          >
            Description <span className="text-foreground-muted">(optional)</span>
          </label>
          <Textarea
            id="occupation-description"
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            rows={3}
            maxLength={1000}
          />
        </div>

        {mutation.isError ? (
          <p
            role="alert"
            className="bg-danger-soft text-danger-foreground rounded-control px-3 py-2 text-table"
          >
            {describeError(mutation.error)}
          </p>
        ) : null}
      </form>

      <DialogFooter>
        <Button variant="secondary" onClick={onDone}>
          Cancel
        </Button>
        <Button
          type="submit"
          form="occupation-form"
          disabled={mutation.isPending || !name.trim() || !category.trim()}
        >
          {mutation.isPending ? "Saving…" : isEdit ? "Save changes" : "Add occupation"}
        </Button>
      </DialogFooter>
    </>
  );
}
