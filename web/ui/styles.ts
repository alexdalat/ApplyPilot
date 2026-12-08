/** Every tappable control is at least 40 px tall. */
export const TOUCH = "inline-flex min-h-10 items-center";
export const PILL = `${TOUCH} justify-center gap-1.5 whitespace-nowrap rounded-full border px-3.5 text-[13px] font-medium transition-opacity disabled:cursor-not-allowed disabled:opacity-50`;
export const PILL_DEFAULT = `${PILL} border-line bg-soft text-ink hover:border-accent`;
export const PILL_PRIMARY = `${PILL} border-accent bg-accent text-white hover:opacity-90`;
