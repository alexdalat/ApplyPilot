import type { Stats } from "@/shared/types";

const COLUMNS = "grid grid-cols-[minmax(0,1fr)_3.5rem_3.5rem_4.5rem] gap-2";

export function Employers({ employers }: { employers: Stats["employers"] }) {
  return (
    <div className="flex flex-col text-[12.5px] tabular-nums">
      <div className={`${COLUMNS} border-b border-line pb-1 text-muted`}>
        <span>Employer</span>
        <span className="text-right">Applied</span>
        <span className="text-right">Replied</span>
        <span className="text-right">Interviews</span>
      </div>
      <ul className="flex flex-col divide-y divide-line">
        {employers.map((employer) => (
          <li key={employer.name} className={`${COLUMNS} py-1`}>
            <span className="wrap-anywhere">{employer.name}</span>
            <span className="text-right">{employer.applied}</span>
            <span className="text-right">{employer.replied}</span>
            <span className="text-right">{employer.interviews}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
