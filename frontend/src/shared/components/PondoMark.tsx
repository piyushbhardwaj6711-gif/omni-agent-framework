interface PondoMarkProps {
  size?: 'sm' | 'md' | 'lg' | 'xl' | '2xl';
  /** Light cream tile for hero surfaces; rich gold tile everywhere else. */
  variant?: 'solid' | 'cream';
}

const sizeClasses: Record<NonNullable<PondoMarkProps['size']>, string> = {
  sm: 'w-9 h-9 rounded-[11px] text-[1.45rem]',
  md: 'w-11 h-11 rounded-xl text-[1.7rem]',
  lg: 'w-14 h-14 rounded-2xl text-4xl',
  xl: 'w-20 h-20 rounded-[1.4rem] text-6xl',
  '2xl':
    'w-28 h-28 sm:w-[7.5rem] sm:h-[7.5rem] rounded-[2rem] sm:rounded-[2.25rem] text-7xl sm:text-[5.5rem]',
};

const variantClasses: Record<NonNullable<PondoMarkProps['variant']>, string> = {
  solid:
    'bg-gradient-to-br from-[#F0C273] via-[#DBA345] to-[#B77B1F] ring-1 ring-inset ring-white/30 shadow-[0_10px_30px_-12px_rgba(151,99,22,0.55)]',
  cream:
    'bg-gradient-to-br from-white via-[#FFFAF1] to-[#FAEBD4] ring-1 ring-[#EFD8B4] shadow-[0_18px_50px_-20px_rgba(151,99,22,0.45)]',
};

/**
 * PONDO brand mark — a warm gold rounded tile with the lowercase "p" glyph.
 */
export default function PondoMark({
  size = 'md',
  variant = 'solid',
}: PondoMarkProps) {
  return (
    <div
      className={`${sizeClasses[size]} ${variantClasses[variant]} flex items-center justify-center shrink-0`}
    >
      <span
        className={`font-black leading-none select-none -mt-1 ${
          variant === 'cream' ? 'text-brand-500' : 'text-white'
        }`}
      >
        p
      </span>
    </div>
  );
}
