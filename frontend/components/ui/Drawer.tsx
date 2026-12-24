"use client";

import { DialogShell, type DialogProps } from "@/components/ui/Dialog";
import { drawerVariants } from "@/lib/motion";

const variants = drawerVariants("right");

export function Drawer(props: DialogProps) {
  return (
    <DialogShell
      {...props}
      variants={variants}
      layoutClassName="justify-end overflow-hidden"
      panelClassName="h-full w-full max-w-md"
    />
  );
}
