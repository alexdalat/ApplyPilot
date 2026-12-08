import type { ButtonHTMLAttributes } from "react";
import { PILL_DEFAULT, PILL_PRIMARY } from "./styles";

export function Button({
  primary = false,
  className = "",
  type = "button",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { primary?: boolean }) {
  return (
    <button
      type={type}
      className={`${primary ? PILL_PRIMARY : PILL_DEFAULT} ${className}`}
      {...props}
    />
  );
}
