interface IconProps {
  className?: string;
}

export function MazeMarkIcon({ className }: IconProps) {
  return (
    <svg
      className={className}
      width="20"
      height="20"
      viewBox="0 0 20 20"
      fill="none"
      aria-hidden="true"
    >
      <rect x="1" y="1" width="18" height="18" stroke="currentColor" strokeWidth="1.5" />
      <path d="M1 7H11V13H7" stroke="currentColor" strokeWidth="1.5" />
      <path d="M13 1V9H19" stroke="currentColor" strokeWidth="1.5" />
      <rect x="13" y="13" width="3" height="3" fill="#A63A2E" />
    </svg>
  );
}

export function AlertIcon({ className }: IconProps) {
  return (
    <svg
      className={className}
      width="16"
      height="16"
      viewBox="0 0 16 16"
      fill="none"
      aria-hidden="true"
    >
      <path
        d="M8 2L14.5 13.5H1.5L8 2Z"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinejoin="miter"
      />
      <path d="M8 6.2V9.8" stroke="currentColor" strokeWidth="1.4" />
      <rect x="7.3" y="11" width="1.4" height="1.4" fill="currentColor" />
    </svg>
  );
}

export function InfoSquareIcon({ className }: IconProps) {
  return (
    <svg
      className={className}
      width="16"
      height="16"
      viewBox="0 0 16 16"
      fill="none"
      aria-hidden="true"
    >
      <rect x="1.5" y="1.5" width="13" height="13" stroke="currentColor" strokeWidth="1.4" />
      <path d="M8 7V11.5" stroke="currentColor" strokeWidth="1.4" />
      <rect x="7.3" y="4.3" width="1.4" height="1.4" fill="currentColor" />
    </svg>
  );
}
