import { statusLabel } from "@/lib/format";

export function Pill({ value }: { value: string }) {
  return <span className={`pill ${value}`}>{statusLabel(value)}</span>;
}
