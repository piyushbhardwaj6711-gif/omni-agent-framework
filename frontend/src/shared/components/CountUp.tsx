import { useCountUp } from '../hooks/useCountUp';
import { useInView } from '../hooks/useInView';

interface CountUpProps {
  value: number;
  duration?: number;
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

/**
 * Animated number that starts once when it enters the viewport.
 * The final value stays in the accessibility tree; only the visual
 * frames are hidden from screen readers.
 */
export default function CountUp({
  value,
  duration = 900,
  decimals = 0,
  prefix = '',
  suffix = '',
  className = '',
}: CountUpProps) {
  const { ref, inView } = useInView<HTMLSpanElement>({ threshold: 0.4 });
  const current = useCountUp(value, {
    enabled: inView,
    duration,
    decimals,
  });

  const finalValue = `${prefix}${formatNumber(value, decimals)}${suffix}`;
  const animatedValue = `${prefix}${formatNumber(current, decimals)}${suffix}`;

  return (
    <span ref={ref} className={className}>
      <span aria-hidden="true">{animatedValue}</span>
      <span className="sr-only">{finalValue}</span>
    </span>
  );
}
