"use client";

import * as m from "framer-motion/m";
import { AnimatePresence, type Variants } from "framer-motion";
import { X } from "lucide-react";
import { useTranslations } from "next-intl";
import { useId, useLayoutEffect, useRef, type ReactNode } from "react";
import { cn } from "@/lib/cn";
import { backdropVariants } from "@/lib/motion";

export interface DialogProps {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: string;
  /** Runs once the panel has gone and focus is back on the page. */
  onClosed?: () => void;
  children: ReactNode;
}

interface DialogShellProps extends DialogProps {
  variants: Variants;
  layoutClassName: string;
  panelClassName: string;
}

/**
 * Shared base for Modal and Drawer. The native <dialog> supplies the focus
 * trap, focus return, Escape and top layer; Framer Motion only moves the panel.
 */
export function DialogShell({ open, onClosed, ...props }: DialogShellProps) {
  return (
    <AnimatePresence onExitComplete={() => onClosed && requestAnimationFrame(onClosed)}>
      {open && <OpenDialog {...props} />}
    </AnimatePresence>
  );
}

function OpenDialog({
  onClose,
  title,
  description,
  children,
  variants,
  layoutClassName,
  panelClassName,
}: Omit<DialogShellProps, "open" | "onClosed">) {
  const t = useTranslations("common");
  const id = useId();
  const ref = useRef<HTMLDialogElement>(null);

  // A layout effect, because its cleanup runs while the dialog is still in the
  // page. Closing it then is what returns focus to the button that opened it.
  useLayoutEffect(() => {
    const dialog = ref.current;
    if (dialog && !dialog.open) dialog.showModal();
    return () => dialog?.close();
  }, []);

  return (
    <m.dialog
      ref={ref}
      aria-labelledby={`${id}-title`}
      aria-describedby={description ? `${id}-description` : undefined}
      onCancel={(event) => {
        // Close through state, so the exit animation can run.
        event.preventDefault();
        onClose();
      }}
      initial="hidden"
      animate="visible"
      exit="exit"
      className={cn(
        "fixed inset-0 m-0 h-dvh max-h-none w-full max-w-none bg-transparent p-0 text-ink backdrop:bg-transparent open:flex",
        layoutClassName,
      )}
    >
      <m.div
        aria-hidden="true"
        variants={backdropVariants}
        onClick={onClose}
        className="absolute inset-0 bg-black/60"
      />
      <m.div
        variants={variants}
        className={cn(
          "relative flex flex-col overflow-y-auto overscroll-contain bg-surface-raised",
          panelClassName,
        )}
      >
        <div className="flex items-start justify-between gap-4 p-5 pb-0 sm:p-6 sm:pb-0">
          <div>
            <h2 id={`${id}-title`} className="text-xl font-bold">
              {title}
            </h2>
            {description && (
              <p id={`${id}-description`} className="mt-1.5 text-sm leading-relaxed text-ink-soft">
                {description}
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label={t("close")}
            className="-mr-2 -mt-2 grid size-11 shrink-0 place-items-center hover:bg-ink/5"
          >
            <X aria-hidden="true" size={20} />
          </button>
        </div>
        <div className="p-5 sm:p-6">{children}</div>
      </m.div>
    </m.dialog>
  );
}
