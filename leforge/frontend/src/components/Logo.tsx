import React from 'react';
import { cn } from '@/lib/utils';

interface LogoProps extends React.HTMLAttributes<HTMLDivElement> {
  iconOnly?: boolean;
}

/** LeForge mark: the "LF." monogram, traced from the brand artwork. */
export const ForgeMark: React.FC<{ className?: string }> = ({ className }) => (
  <svg
    viewBox="0 0 201 155"
    className={cn('h-8 w-auto shrink-0 text-slate-900', className)}
    role="img"
    aria-label="LeForge"
  >
    <path d="M0 0h28v127h70v28H0z" fill="currentColor" />
    <path d="M101 0h100v29h-71v33h50v29h-50v64h-29z" fill="currentColor" />
    <path d="M172 128h27v27h-27z" fill="currentColor" />
  </svg>
);

const Logo: React.FC<LogoProps> = ({ className, iconOnly = false }) => {
  return (
    <div className={cn('flex items-center gap-2', className)}>
      <ForgeMark />
      {!iconOnly && (
        <span className="text-2xl font-bold tracking-tight text-slate-900">LeForge</span>
      )}
    </div>
  );
};

export default Logo;
