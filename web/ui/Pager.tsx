import Link from "next/link";
import { TOUCH } from "./styles";

/** Previous and next links around "Page N of M"; nothing when everything fits on one page. */
export function Pager({
  page,
  pages,
  href,
}: {
  page: number;
  pages: number;
  href: (page: number) => string;
}) {
  if (pages <= 1) return null;
  return (
    <nav className="flex items-center justify-between gap-4 text-[13px] sm:justify-center">
      {page > 1 ? (
        <Link className={`${TOUCH} px-2`} href={href(page - 1)}>
          ← Previous
        </Link>
      ) : (
        <span />
      )}
      <span className="text-muted tabular-nums">
        Page {page} of {pages}
      </span>
      {page < pages ? (
        <Link className={`${TOUCH} px-2`} href={href(page + 1)}>
          Next →
        </Link>
      ) : (
        <span />
      )}
    </nav>
  );
}
