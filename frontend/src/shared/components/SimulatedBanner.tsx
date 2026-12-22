import { Zap } from 'lucide-react';

/**
 * Demo-mode disclosure pill. Rendered inline (top bar, page headers) rather
 * than as a full-width strip, keeping the interface quiet while preserving
 * the simulated-data notice.
 */
export default function SimulatedBanner() {
  return (
    <span className="inline-flex items-center gap-1.5 bg-warning-100 border border-warning-200 px-2.5 py-1 text-xs font-semibold text-warning-700 rounded-full whitespace-nowrap">
      <Zap className="h-3.5 w-3.5 fill-warning-500 text-warning-700 shrink-0" />
      <span>Mocked delivery</span>
    </span>
  );
}
