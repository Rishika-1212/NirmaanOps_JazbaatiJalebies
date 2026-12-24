"use client";

import { DialogShell, type DialogProps } from "@/components/ui/Dialog";
import { modalVariants } from "@/lib/motion";

export function Modal(props: DialogProps) {
  return (
    <DialogShell
      {...props}
      variants={modalVariants}
      layoutClassName="items-center justify-center p-4"
      panelClassName="max-h-full w-full max-w-md"
    />
  );
}
