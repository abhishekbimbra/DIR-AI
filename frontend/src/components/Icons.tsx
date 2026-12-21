import type { JSX } from "react";

function iconProps() {
  return {
    viewBox: "0 0 24 24",
    width: 16,
    height: 16,
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.5,
    strokeLinecap: "round",
    strokeLinejoin: "round",
    "aria-hidden": true,
  } as const;
}

export function FolderIcon(): JSX.Element {
  return (
    <svg {...iconProps()}>
      <path d="M3.5 7.2A2.2 2.2 0 0 1 5.7 5h3.5l1.8 2.1h7.3a2.2 2.2 0 0 1 2.2 2.2v7.5a2.2 2.2 0 0 1-2.2 2.2H5.7a2.2 2.2 0 0 1-2.2-2.2V7.2Z" />
    </svg>
  );
}

export function ShieldIcon(): JSX.Element {
  return (
    <svg {...iconProps()}>
      <path d="M12 3.2 5.2 6v5.1c0 4.2 2.7 7.7 6.8 9.3 4.1-1.6 6.8-5.1 6.8-9.3V6L12 3.2Z" />
      <path d="m9.2 11.9 2 2 3.7-3.9" />
    </svg>
  );
}

export function SendIcon(): JSX.Element {
  return (
    <svg {...iconProps()}>
      <path d="M12 19V5" />
      <path d="m6.5 10.5 5.5-5.5 5.5 5.5" />
    </svg>
  );
}

export function CheckIcon(): JSX.Element {
  return (
    <svg {...iconProps()}>
      <path d="m5 12.5 4.4 4.4L19 7.3" />
    </svg>
  );
}

export function XIcon(): JSX.Element {
  return (
    <svg {...iconProps()}>
      <path d="M6.5 6.5 17.5 17.5M17.5 6.5 6.5 17.5" />
    </svg>
  );
}

export function ArrowUpRightIcon(): JSX.Element {
  return (
    <svg {...iconProps()}>
      <path d="M7 17 17 7" />
      <path d="M8.5 7H17v8.5" />
    </svg>
  );
}

export function SparkIcon(): JSX.Element {
  return (
    <svg {...iconProps()}>
      <path d="M12 3.5c.5 4.4 2.6 6.5 7 7-4.4.5-6.5 2.6-7 7-.5-4.4-2.6-6.5-7-7 4.4-.5 6.5-2.6 7-7Z" />
    </svg>
  );
}

export function EyeIcon(): JSX.Element {
  return (
    <svg {...iconProps()}>
      <path d="M2.8 12s3.3-5.5 9.2-5.5 9.2 5.5 9.2 5.5-3.3 5.5-9.2 5.5S2.8 12 2.8 12Z" />
      <circle cx="12" cy="12" r="2.6" />
    </svg>
  );
}

export function LockIcon(): JSX.Element {
  return (
    <svg {...iconProps()}>
      <rect x="5.2" y="10.5" width="13.6" height="9.3" rx="2" />
      <path d="M8.6 10.5V8a3.4 3.4 0 0 1 6.8 0v2.5" />
      <path d="M12 14.4v1.8" />
    </svg>
  );
}

export function CommandIcon(): JSX.Element {
  return (
    <svg {...iconProps()}>
      <path d="m6.5 7.5 4.5 4.5-4.5 4.5" />
      <path d="M13 16.5h4.5" />
    </svg>
  );
}

export function MoonIcon(): JSX.Element {
  return (
    <svg {...iconProps()}>
      <path d="M20 14.4A8 8 0 0 1 9.6 4 8 8 0 1 0 20 14.4Z" />
    </svg>
  );
}

export function SunIcon(): JSX.Element {
  return (
    <svg {...iconProps()}>
      <circle cx="12" cy="12" r="3.8" />
      <path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4" />
    </svg>
  );
}

export function UserIcon(): JSX.Element {
  return (
    <svg {...iconProps()}>
      <circle cx="12" cy="8.2" r="3" />
      <path d="M5.5 19.5c.8-3.4 3.2-5.2 6.5-5.2s5.7 1.8 6.5 5.2" />
    </svg>
  );
}
