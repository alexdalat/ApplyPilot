export function LoginAlerts({ labels }: { labels: string[] }) {
  return labels.map((label) => (
    <span
      key={label}
      className="whitespace-nowrap rounded-full border border-gd px-2 py-0.5 text-[12.5px] text-gd"
    >
      {label}
    </span>
  ));
}
