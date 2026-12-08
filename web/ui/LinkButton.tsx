import Link from "next/link";
import type { ReactNode } from "react";
import { PILL_DEFAULT } from "./styles";

/** A link styled as a button; `external` opens a new tab, `download` saves the file. */
export function LinkButton({
  href,
  external = false,
  download = false,
  children,
}: {
  href: string;
  external?: boolean;
  download?: boolean;
  children: ReactNode;
}) {
  if (external)
    return (
      <a href={href} target="_blank" rel="noopener" className={PILL_DEFAULT}>
        {children}
      </a>
    );
  if (download)
    return (
      <a href={href} download className={PILL_DEFAULT}>
        {children}
      </a>
    );
  return (
    <Link href={href} className={PILL_DEFAULT}>
      {children}
    </Link>
  );
}
