/**
 * Format a number in Indian Rupee format with proper grouping.
 * e.g. 9000000 -> "₹90,00,000"
 */
export function formatINR(amount: number): string {
  const formatted = amount.toLocaleString('en-IN', {
    maximumFractionDigits: 0,
    style: 'currency',
    currency: 'INR',
  });
  return formatted;
}

/**
 * Compact domain-native deal price formatter.
 * e.g. 9200000 -> "₹92 L", 11200000 -> "₹1.12 Cr"
 */
export function formatDealPrice(val?: number | null, currency = 'INR'): string {
  if (val == null || !Number.isFinite(val)) return '—';
  if (currency.toUpperCase() === 'INR') {
    if (val >= 10_000_000) {
      const cr = val / 10_000_000;
      const num = cr % 1 === 0 ? cr.toFixed(0) : Number(cr.toFixed(2)).toString();
      return `₹${num} Cr`;
    }
    if (val >= 100_000) {
      const lakhs = val / 100_000;
      const num = lakhs % 1 === 0 ? lakhs.toFixed(0) : Number(lakhs.toFixed(2)).toString();
      return `₹${num} L`;
    }
    return `₹${val.toLocaleString('en-IN')}`;
  }
  return `${currency} ${val.toLocaleString()}`;
}

/**
 * Format a price given in lakhs.
 * e.g. 90 -> "₹90 Lakhs", 120 -> "₹1.20 Cr"
 */
export function formatLakhs(lakhs: number): string {
  if (lakhs >= 100) {
    const cr = lakhs / 100;
    return `₹${cr.toFixed(2)} Cr`;
  }
  return `₹${lakhs} Lakhs`;
}

/**
 * Format square footage with comma separators.
 * e.g. 1250 -> "1,250 sq.ft"
 */
export function formatArea(sqft: number): string {
  return `${sqft.toLocaleString('en-IN')} sq.ft`;
}

/**
 * Get Tailwind CSS classes for lead temperature indicators.
 */
export function getTemperatureColor(temp: string): string {
  const upper = temp.toUpperCase();
  switch (upper) {
    case 'HOT':
      return 'bg-danger-100 text-danger-400 border-danger-200';
    case 'WARM':
      return 'bg-warning-100 text-warning-400 border-warning-200';
    case 'COLD':
      return 'bg-peach-500/10 text-brand-700 border-peach-500/20';
    default:
      return 'bg-canvas-raised text-ivory-muted border-bronze';
  }
}

/**
 * Get Tailwind CSS classes for lead status badges.
 */
export function getStatusColor(status: string): string {
  const upper = status.toUpperCase();
  switch (upper) {
    case 'NEW':
      return 'bg-peach-100 text-brand-800';
    case 'CONTACTED':
      return 'bg-brand-100 text-brand-800';
    case 'QUALIFIED':
      return 'bg-success-100 text-success-700';
    case 'NEGOTIATING':
      return 'bg-warning-100 text-warning-700';
    case 'CONVERTED':
      return 'bg-success-200 text-success-700';
    case 'LOST':
      return 'bg-canvas-raised text-ivory-muted';
    case 'SITE_VISIT_SCHEDULED':
      return 'bg-peach-200 text-peach-800';
    default:
      return 'bg-canvas-raised text-ivory-muted';
  }
}

/**
 * Get a BHK label string.
 * e.g. 3 -> "3 BHK"
 */
export function getBHKLabel(bhk: number): string {
  return `${bhk} BHK`;
}
