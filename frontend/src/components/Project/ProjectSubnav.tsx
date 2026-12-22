import { useNavigate } from 'react-router-dom';
import { MoreHorizontal } from 'lucide-react';
import { SectionTabs } from '@/components/ui';
import { MenuButton } from './MenuButton';
import { PROJECT_TOOLS, type ProjectToolId } from './projectTools';

export { projectSourcesPath } from './projectTools';

export type ProjectSubnavTab = ProjectToolId;

interface ProjectSubnavProps {
  projectId: string;
  active: ProjectSubnavTab;
  className?: string;
}

/**
 * The tab row under a project's header, from the shared project tool list.
 * Tools marked `more` sit in a "More" menu, and show as a tab while open.
 */
export default function ProjectSubnav({ projectId, active, className = 'mt-4' }: ProjectSubnavProps) {
  const navigate = useNavigate();
  const tabs = PROJECT_TOOLS.filter((t) => t.tab === 'main' || t.id === active);
  const more = PROJECT_TOOLS.filter((t) => t.tab === 'more' && t.id !== active);
  return (
    <div className={`flex min-w-0 items-end gap-2 ${className}`}>
      <div className="min-w-0 flex-1">
        <SectionTabs
          label="Project sections"
          active={active}
          tabs={tabs.map((t) => ({ id: t.id, label: t.label, to: t.to(projectId) }))}
        />
      </div>
      {more.length > 0 && (
        <MenuButton
          label="More"
          icon={<MoreHorizontal size={14} aria-hidden />}
          variant="ghost"
          size="sm"
          className="mb-1 shrink-0"
          items={more.map((t) => ({
            key: t.id,
            label: t.label,
            hint: t.description,
            icon: <t.icon size={14} aria-hidden />,
            onSelect: () => navigate(t.to(projectId)),
          }))}
        />
      )}
    </div>
  );
}
