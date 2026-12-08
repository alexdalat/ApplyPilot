import type { ChangeEventHandler } from "react";

export function Select({
  label,
  name,
  defaultValue,
  options,
  onChange,
}: {
  label: string;
  name: string;
  defaultValue: string;
  options: readonly { value: string; label: string }[];
  onChange?: ChangeEventHandler<HTMLSelectElement>;
}) {
  return (
    <label className="flex min-w-0 flex-col gap-1 text-[12.5px] text-muted sm:flex-row sm:items-center sm:gap-2">
      {label}
      <select
        name={name}
        defaultValue={defaultValue}
        onChange={onChange}
        className="min-h-10 w-full rounded-md border border-line bg-panel px-2 text-[13px] text-ink sm:w-auto"
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
  );
}
