import { type ReactNode } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ChevronLeft, type LucideIcon } from 'lucide-react';
import FilterScopeNotice from '@/components/common/FilterScopeNotice';
import { usePageHeader } from '@/components/ui/usePageHeader';

interface PageHeaderProps {
  title: string;
  subtitle?: ReactNode;
  description?: ReactNode;
  icon?: LucideIcon;
  iconColor?: string;
  backTo?: string | -1;
  /** Label shown next to the back chevron. Defaults to "Back". */
  backLabel?: string;
  actions?: ReactNode;
  children?: ReactNode;
  /**
   * Whether this page applies the filter chips. On a log page (a route with
   * ``:eventLogId``) the header shows the scope notice: "Filtered" for
   * ``applied``, otherwise a warning that the page shows the full log. Pass
   * ``none`` only when the page renders its own notice (U-018).
   */
  filterScope?: 'applied' | 'ignored' | 'none';
}

export default function PageHeader({
  title,
  subtitle,
  description,
  icon: Icon,
  iconColor = 'text-accent',
  backTo,
  backLabel = 'Back',
  actions,
  children,
  filterScope = 'ignored',
}: PageHeaderProps) {
  usePageHeader();
  const navigate = useNavigate();
  const { eventLogId } = useParams<{ eventLogId?: string }>();

  const handleBack = () => {
    if (backTo === -1) navigate(-1);
    else if (typeof backTo === 'string') navigate(backTo);
  };

  return (
    <div>
      {backTo !== undefined && (
        <button
          onClick={handleBack}
          className="breadcrumb"
          aria-label={`${backLabel} (go back)`}
        >
          <ChevronLeft size={14} strokeWidth={2.2} />
          <span>{backLabel}</span>
        </button>
      )}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2.5">
            {Icon && (
              <div className={`flex h-8 w-8 items-center justify-center rounded-lg bg-accent/10 ${iconColor}`}>
                <Icon size={16} />
              </div>
            )}
            <h1 className="page-title">{title}</h1>
          </div>
          {description && (
            <p className="mt-1.5 max-w-3xl text-[14px] leading-relaxed text-fg-secondary">{description}</p>
          )}
          {subtitle && (
            <p className="mt-1 text-[12px] text-fg-muted">{subtitle}</p>
          )}
          {children}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2 sm:shrink-0">{actions}</div>}
      </div>
      {eventLogId && filterScope !== 'none' && (
        <FilterScopeNotice eventLogId={eventLogId} applied={filterScope === 'applied'} />
      )}
    </div>
  );
}
