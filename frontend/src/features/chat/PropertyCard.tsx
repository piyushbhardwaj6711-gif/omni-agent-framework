import { motion } from 'framer-motion';
import {
  MapPin,
  Home,
  Ruler,
  IndianRupee,
  Shield,
  Calendar,
  Star,
} from 'lucide-react';
import Badge from '../../shared/components/Badge';
import type { Property } from '../../services/types';
import { formatLakhs, formatArea, getBHKLabel } from '../../domains/real-estate/utils';

interface PropertyCardProps {
  property: Property;
  matchScore?: number;
  emiEstimate?: string;
  onBookVisit?: (property: Property) => void;
}

export default function PropertyCard({
  property,
  matchScore,
  emiEstimate,
  onBookVisit,
}: PropertyCardProps) {
  const displayAmenities = property.amenities?.slice(0, 4) ?? [];

  return (
    <motion.div
      initial={{ opacity: 0, y: 10, scale: 0.97 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      transition={{ duration: 0.35, ease: 'easeOut' }}
      className="relative bg-canvas-overlay rounded-xl border border-bronze shadow-card overflow-hidden hover:border-bronze-light transition-colors"
    >
      {/* Accent stripe */}
      <div className="absolute left-0 top-0 bottom-0 w-1 bg-gradient-to-b from-brand-400 to-brand-600" />

      <div className="pl-4 pr-4 py-3.5">
        {/* Header */}
        <div className="flex items-start justify-between gap-2 mb-2">
          <div className="min-w-0">
            <h4 className="font-semibold text-ivory text-sm leading-tight break-words">
              {property.name}
            </h4>
            <p className="text-xs text-ivory-muted mt-0.5 break-words">
              {property.developer}
            </p>
          </div>
          {matchScore !== undefined && (
            <div className="shrink-0">
              <Badge
                variant={matchScore >= 80 ? 'success' : matchScore >= 50 ? 'warning' : 'default'}
                size="sm"
              >
                <Star className="h-3 w-3 mr-0.5" />
                {matchScore}% Match
              </Badge>
            </div>
          )}
        </div>

        {/* Info grid */}
        <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs text-ivory-muted mb-2.5">
          <div className="flex items-start gap-1.5 min-w-0">
            <MapPin className="h-3.5 w-3.5 mt-0.5 text-ivory-muted shrink-0" />
            <span className="min-w-0 break-words">
              {property.address?.area}, {property.address?.city}
            </span>
          </div>
          <div className="flex items-center gap-1.5 min-w-0">
            <Home className="h-3.5 w-3.5 text-ivory-muted shrink-0" />
            <span className="min-w-0 break-words">{getBHKLabel(property.bhk)}</span>
          </div>
          <div className="flex items-center gap-1.5 min-w-0">
            <Ruler className="h-3.5 w-3.5 text-ivory-muted shrink-0" />
            <span className="min-w-0 break-words">{formatArea(property.area_sqft)}</span>
          </div>
          <div className="flex items-center gap-1.5 min-w-0">
            <IndianRupee className="h-3.5 w-3.5 text-ivory-muted shrink-0" />
            <span className="font-semibold text-ivory break-words">
              {formatLakhs(property.price_lakhs)}
            </span>
          </div>
        </div>

        {/* Price per sqft */}
        {property.price_per_sqft > 0 && (
          <p className="text-xs text-ivory-muted mb-2">
            ₹{property.price_per_sqft.toLocaleString('en-IN')}/sq.ft
          </p>
        )}

        {/* EMI Estimate */}
        {emiEstimate && (
          <div className="flex items-start gap-1.5 text-xs font-medium text-success-700 bg-success-100 border border-success-200 rounded-lg px-2.5 py-1.5 mb-2">
            <IndianRupee className="h-3.5 w-3.5 mt-0.5 shrink-0" />
            <span className="min-w-0 break-words">EMI: ~{emiEstimate}/month</span>
          </div>
        )}

        {/* Amenities */}
        {displayAmenities.length > 0 && (
          <div className="flex flex-wrap gap-1.5 mb-2.5">
            {displayAmenities.map((amenity) => (
              <span
                key={amenity}
                className="text-xs bg-canvas-raised text-ivory-muted border border-bronze-faint rounded-full px-2.5 py-0.5"
              >
                {amenity}
              </span>
            ))}
            {property.amenities && property.amenities.length > 4 && (
              <span className="text-xs text-ivory-muted self-center">
                +{property.amenities.length - 4} more
              </span>
            )}
          </div>
        )}

        {/* Footer: RERA + actions */}
        <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-bronze-faint">
          <div className="flex items-start gap-1.5 min-w-0 text-xs text-ivory-muted">
            <Shield className="h-3.5 w-3.5 mt-0.5 shrink-0" />
            <span className="min-w-0 break-all">RERA: {property.rera_id}</span>
          </div>
          {property.possession_date && (
            <div className="flex items-center gap-1 shrink-0 text-xs text-ivory-muted">
              <Calendar className="h-3.5 w-3.5" />
              <span>{property.possession_date}</span>
            </div>
          )}
        </div>

        {/* Book Visit button */}
        {onBookVisit && (
          <button
            onClick={() => onBookVisit(property)}
            className="mt-2.5 w-full py-2 rounded-lg bg-brand-500 text-ink text-xs font-semibold hover:bg-brand-hover transition-colors"
          >
            📅 Book Site Visit
          </button>
        )}
      </div>
    </motion.div>
  );
}
