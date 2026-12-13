interface CountUpProps {
  value: number;
  decimals?: number;
  prefix?: string;
  suffix?: string;
  className?: string;
}

function formatNumber(value: number, decimals: number): string {
  return new Intl.NumberFormat('en-IN', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(value);
}

// Show the real total on first paint, including when a card scrolls into view.
export default function CountUp({
  value,
  decimals = 0,
  prefix = '',
  suffix = '',
  className = '',
}: CountUpProps) {
  return (
    <span className={`tabular-nums ${className}`}>
      {prefix}{formatNumber(value, decimals)}{suffix}
    </span>
  );
}
