interface ScoreGaugeProps {
  score: number;
  size?: number;
  label?: string;
}

function getScoreColor(score: number): string {
  if (score <= 30) return '#7F1912'; // danger-700 (>= 8.5:1 on white)
  if (score <= 60) return '#6E3F00'; // warning-700 (>= 8.1:1 on white)
  return '#14532D'; // success-700 (>= 9.5:1 on white)
}

function getScoreTrackColor(score: number): string {
  if (score <= 30) return '#F8C8C4'; // danger-200
  if (score <= 60) return '#F9DE9D'; // warning-200
  return '#C6E6CF'; // success-200
}

export default function ScoreGauge({
  score,
  size = 80,
  label,
}: ScoreGaugeProps) {
  const strokeWidth = 6;
  const radius = (size - strokeWidth) / 2;
  const circumference = 2 * Math.PI * radius;
  const progress = Math.min(Math.max(score, 0), 100);
  const offset = circumference - (progress / 100) * circumference;
  const color = getScoreColor(score);
  const trackColor = getScoreTrackColor(score);

  return (
    <div className="flex flex-col items-center gap-1">
      <div className="relative" style={{ width: size, height: size }}>
        <svg
          aria-hidden="true"
          width={size}
          height={size}
          className="-rotate-90"
          viewBox={`0 0 ${size} ${size}`}
        >
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            stroke={trackColor}
            strokeWidth={strokeWidth}
          />
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            stroke={color}
            strokeWidth={strokeWidth}
            strokeLinecap="round"
            strokeDasharray={circumference}
            strokeDashoffset={offset}
          />
        </svg>
        <div className="absolute inset-0 flex items-center justify-center">
          <span className="text-lg font-bold tabular-nums" style={{ color }}>
            <span className="sr-only">Lead score </span>
            {score}
            <span className="sr-only"> out of 100</span>
          </span>
        </div>
      </div>
      {label && (
        <span className="text-xs text-ivory-muted font-medium">{label}</span>
      )}
    </div>
  );
}
