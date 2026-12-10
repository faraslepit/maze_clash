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

export function ArrowUpIcon({ className }: IconProps) {
  return (
    <svg className={className} width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <path d="M8 13V3M8 3L3.5 7.5M8 3L12.5 7.5" stroke="currentColor" strokeWidth="1.6" />
    </svg>
  );
}

export function ArrowDownIcon({ className }: IconProps) {
  return (
    <svg className={className} width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <path d="M8 3V13M8 13L3.5 8.5M8 13L12.5 8.5" stroke="currentColor" strokeWidth="1.6" />
    </svg>
  );
}

export function ArrowLeftIcon({ className }: IconProps) {
  return (
    <svg className={className} width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <path d="M13 8H3M3 8L7.5 3.5M3 8L7.5 12.5" stroke="currentColor" strokeWidth="1.6" />
    </svg>
  );
}

export function ArrowRightIcon({ className }: IconProps) {
  return (
    <svg className={className} width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <path d="M3 8H13M13 8L8.5 3.5M13 8L8.5 12.5" stroke="currentColor" strokeWidth="1.6" />
    </svg>
  );
}

export function SelfMarkerIcon({ className }: IconProps) {
  return (
    <svg className={className} width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden="true">
      <rect x="2" y="2" width="10" height="10" fill="#ECEAE4" stroke="#0B0B0C" strokeWidth="1.2" />
    </svg>
  );
}

export function OpponentMarkerIcon({ className }: IconProps) {
  return (
    <svg className={className} width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden="true">
      <path d="M7 1.5L12.5 7L7 12.5L1.5 7Z" fill="#C94D3F" stroke="#0B0B0C" strokeWidth="1.2" />
    </svg>
  );
}

export function ExitMarkerIcon({ className }: IconProps) {
  return (
    <svg className={className} width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden="true">
      <rect x="1.5" y="1.5" width="11" height="11" stroke="#ECEAE4" strokeWidth="1.2" />
      <rect x="4" y="4" width="6" height="6" stroke="#ECEAE4" strokeWidth="1.2" />
    </svg>
  );
}
