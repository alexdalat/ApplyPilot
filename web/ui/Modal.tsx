"use client";

import { type ReactNode, useEffect, useRef } from "react";

/** A native modal <dialog>; `dismissable` lets a tap outside close it (off for forms holding typed text). */
export function Modal({
  open,
  onClose,
  title,
  actions,
  dismissable = true,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  actions?: ReactNode;
  dismissable?: boolean;
  children: ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (open && !element.open) element.showModal();
    if (!open && element.open) element.close();
  }, [open]);

  return (
    <dialog
      ref={dialog}
      onClose={onClose}
      closedby={dismissable ? "any" : "closerequest"}
      className="m-auto max-h-[calc(100dvh-1.5rem)] w-[min(720px,calc(100vw-1.5rem))] overflow-y-auto rounded-[10px] border border-line bg-panel p-0 text-ink backdrop:bg-black/40"
    >
      <header className="sticky top-0 z-10 flex items-center gap-2 border-b border-line bg-panel px-4 py-2">
        <h2 className="min-w-0 flex-1 font-semibold leading-snug">{title}</h2>
        {actions}
        <button
          type="button"
          aria-label="Close"
          onClick={() => dialog.current?.close()}
          className="inline-flex size-10 shrink-0 items-center justify-center rounded-full text-[20px] leading-none text-muted hover:bg-soft hover:text-ink"
        >
          ×
        </button>
      </header>
      {open && children}
    </dialog>
  );
}
