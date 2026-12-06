interface SuccessCheckProps {
  className?: string;
}

/** Self-drawing checkmark. Colour comes from the surrounding text token. */
export default function SuccessCheck({
  className = 'w-4 h-4',
}: SuccessCheckProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
      className={`draw-check ${className}`}
    >
      <path
        d="M5 12.5 10 17.5 19 7.5"
        stroke="currentColor"
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
