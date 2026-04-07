interface Props {
  value: number | null;
}

export function SentimentBadge({ value }: Props) {
  if (value === null || value === undefined) return null;

  const label = value >= 0.3 ? "Positive" : value <= -0.3 ? "Negative" : "Neutral";
  const className =
    value >= 0.3
      ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300"
      : value <= -0.3
        ? "bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300"
        : "bg-zinc-100 text-zinc-600 dark:bg-zinc-800 dark:text-zinc-400";

  return (
    <span
      className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${className}`}
    >
      {label}
    </span>
  );
}
