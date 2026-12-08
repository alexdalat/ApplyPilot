"use client";

import { useState } from "react";
import { Button } from "@/ui/Button";
import { LinkButton } from "@/ui/LinkButton";
import { Modal } from "@/ui/Modal";

export function CoverLetterDialog({
  text,
  pdfHref,
}: {
  text: string;
  pdfHref: string | null;
}) {
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  return (
    <>
      <Button
        onClick={() => {
          setCopied(false);
          setOpen(true);
        }}
      >
        Cover letter
      </Button>
      <Modal
        open={open}
        onClose={() => setOpen(false)}
        title="Cover letter"
        actions={
          <>
            <Button
              onClick={() =>
                navigator.clipboard.writeText(text).then(() => setCopied(true))
              }
            >
              {copied ? "Copied" : "Copy"}
            </Button>
            {pdfHref && (
              <LinkButton href={pdfHref} download>
                PDF
              </LinkButton>
            )}
          </>
        }
      >
        <p className="whitespace-pre-wrap px-5 py-4 text-[14.5px] leading-relaxed">
          {text}
        </p>
      </Modal>
    </>
  );
}
