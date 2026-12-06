import Image from "next/image";
import React from "react";

interface BrandLogoProps {
  size?: "sm" | "md" | "lg";
  showText?: boolean;
  subtitle?: string;
  compact?: boolean;
  className?: string;
}

const SIZE_MAP = {
  sm: { px: 24, box: "h-7 w-7 rounded-md p-1" },
  md: { px: 28, box: "h-8 w-8 rounded-lg p-1" },
  lg: { px: 38, box: "h-11 w-11 rounded-xl p-1.5" },
} as const;

export function BrandLogo({
  size = "md",
  showText = true,
  subtitle,
  compact = false,
  className = "",
}: BrandLogoProps) {
  const { px, box } = SIZE_MAP[size];

  return (
    <span className={`inline-flex items-center gap-2.5 ${className}`}>
      <span
        className={`inline-flex shrink-0 items-center justify-center border border-border/80 bg-elevated/80 ${box}`}
      >
        <Image
          src="/logo.png"
          alt="Trading Journal logo"
          width={px}
          height={px}
          unoptimized
          priority
          className="h-full w-full object-contain"
        />
      </span>
      {showText && (
        <span className="min-w-0 leading-tight">
          <span
            className={`block truncate font-semibold tracking-tight text-ink ${
              compact ? "text-sm" : "text-sm"
            }`}
          >
            Trading Journal
          </span>
          {subtitle && (
            <span className="block truncate font-mono text-[10px] tracking-wider text-muted">
              {subtitle}
            </span>
          )}
        </span>
      )}
    </span>
  );
}
