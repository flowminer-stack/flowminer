import { useEffect, useState } from 'react';
import { BookTemplate, Plus, Download, Target, AlertTriangle, ChevronDown, Save } from 'lucide-react';
import { templates as templatesApi } from '@/api/client';
import type { ProcessTemplate } from '@/types';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import Modal from '@/components/common/Modal';
import { Button, EmptyState, Page, PageHeader, Pill } from '@/components/ui';
import { useUIStore } from '@/store';
import { useWriteLock } from '@/store/authStore';

const templateCategories = [
  'Order-to-Cash',
  'Procure-to-Pay',
  'Lead-to-Cash',
  'Incident Management',
  'HR Onboarding',
  'Claims Processing',
  'Supply Chain',
  'Custom',
];

export default function TemplatesPage() {
  const addNotification = useUIStore((s) => s.addNotification);
  const lock = useWriteLock();

  const [templateList, setTemplateList] = useState<ProcessTemplate[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedTemplate, setSelectedTemplate] =
    useState<ProcessTemplate | null>(null);
  const [showCreateModal, setShowCreateModal] = useState(false);

  // Create form state
  const [createName, setCreateName] = useState('');
  const [createCategory, setCreateCategory] = useState('Custom');
  const [createDescription, setCreateDescription] = useState('');
  const [createActivities, setCreateActivities] = useState('');
  const [createSaving, setCreateSaving] = useState(false);

  useEffect(() => {
    loadTemplates();
  }, []);

  const loadTemplates = async () => {
    setLoading(true);
    try {
      const list = await templatesApi.list();
      setTemplateList(list);
    } catch {
      addNotification({
        type: 'error',
        title: 'Failed to load templates',
      });
    } finally {
      setLoading(false);
    }
  };

  const handleSeedTemplates = async () => {
    if (lock) return;
    try {
      await templatesApi.seed();
      addNotification({
        type: 'success',
        title: 'Templates loaded',
        message: 'The built-in templates are ready.',
      });
      loadTemplates();
    } catch {
      addNotification({ type: 'error', title: 'Could not load the built-in templates' });
    }
  };

  const resetCreateForm = () => {
    setCreateName('');
    setCreateCategory('Custom');
    setCreateDescription('');
    setCreateActivities('');
  };

  const handleCreateTemplate = async () => {
    if (lock) return;
    if (!createName.trim()) {
      addNotification({
        type: 'error',
        title: 'Validation error',
        message: 'Template name is required.',
      });
      return;
    }

    const activitiesList = createActivities
      .split(',')
      .map((a) => a.trim())
      .filter((a) => a.length > 0);

    setCreateSaving(true);
    try {
      await templatesApi.create({
        name: createName.trim(),
        category: createCategory,
        description: createDescription.trim(),
        expected_activities: activitiesList,
        kpis: [],
        anti_patterns: [],
        reference_model: {},
        is_builtin: false,
      });
      await loadTemplates();
      setShowCreateModal(false);
      resetCreateForm();
      addNotification({
        type: 'success',
        title: 'Template created',
        message: `${createName.trim()} is ready.`,
      });
    } catch {
      addNotification({
        type: 'error',
        title: 'Failed to create template',
      });
    } finally {
      setCreateSaving(false);
    }
  };

  const header = (
    <PageHeader
      title="Process templates"
      subtitle="Reference models for common processes: the steps you expect, the KPIs to hit and the patterns to avoid."
      actions={
        <>
          <Button
            size="lg"
            icon={<Download size={15} />}
            onClick={handleSeedTemplates}
            disabled={!!lock}
            title={lock ?? 'Add the built-in templates to this workspace'}
          >
            Load built-in templates
          </Button>
          <Button
            variant="primary"
            size="lg"
            icon={<Plus size={15} />}
            onClick={() => setShowCreateModal(true)}
            disabled={!!lock}
            title={lock ?? undefined}
          >
            New template
          </Button>
        </>
      }
    />
  );

  if (loading) {
    return (
      <Page>
        {header}
        <LoadingSpinner size="md" text="Loading templates…" />
      </Page>
    );
  }

  // Group by category
  const categories = templateList.reduce<Record<string, ProcessTemplate[]>>((acc, template) => {
    const cat = template.category || 'Other';
    if (!acc[cat]) acc[cat] = [];
    acc[cat].push(template);
    return acc;
  }, {});

  return (
    <Page>
      {header}

      {templateList.length === 0 ? (
        <EmptyState
          icon={BookTemplate}
          title="No templates yet"
          description="FlowMiner ships reference models for order to cash, procure to pay, incident management and more. Load them, then compare a log against the one that fits."
          action={
            <Button
              variant="primary"
              icon={<Download size={14} />}
              onClick={handleSeedTemplates}
              disabled={!!lock}
              title={lock ?? undefined}
            >
              Load built-in templates
            </Button>
          }
        />
      ) : (
        Object.entries(categories).map(([category, templates]) => (
          <section key={category} aria-labelledby={`tpl-${category}`} className="flex flex-col gap-3">
            <h2 id={`tpl-${category}`} className="m-0 flex items-center gap-2 text-[16px] font-semibold text-fg">
              {category}
              <Pill shape="count">{templates.length}</Pill>
            </h2>
            <div className="grid grid-cols-[repeat(auto-fill,minmax(280px,1fr))] gap-3.5">
              {templates.map((template) => (
                <button
                  key={template.id}
                  type="button"
                  onClick={() => setSelectedTemplate(template)}
                  className="flex flex-col items-start gap-2 rounded-xl border border-line bg-surface-2 px-5 py-4 text-left transition-colors hover:bg-surface-3"
                >
                  <div className="flex w-full items-start justify-between gap-2">
                    <h3 className="m-0 text-[14px] font-semibold text-fg">{template.name}</h3>
                    {template.is_builtin && <Pill shape="tag">Built-in</Pill>}
                  </div>
                  <p className="m-0 line-clamp-2 text-[13px] text-fg-secondary">{template.description}</p>
                  <p className="m-0 mt-auto pt-1 text-[12px] text-fg-muted">
                    <span className="font-mono">{template.expected_activities.length}</span> steps ·{' '}
                    <span className="font-mono">{template.kpis.length}</span> KPIs ·{' '}
                    <span className="font-mono">{template.anti_patterns.length}</span> patterns to avoid
                  </p>
                </button>
              ))}
            </div>
          </section>
        ))
      )}


      {/* Template Detail Modal */}
      <Modal
        isOpen={selectedTemplate !== null}
        onClose={() => setSelectedTemplate(null)}
        title={selectedTemplate?.name ?? ''}
        size="lg"
        footer={
          <button
            onClick={() => setSelectedTemplate(null)}
            className="btn-secondary"
          >
            Close
          </button>
        }
      >
        {selectedTemplate && (
          <div className="space-y-6">
            <p className="text-[12px] text-fg-muted">
              {selectedTemplate.description}
            </p>

            {/* Expected Activities */}
            <div>
              <h3 className="text-[13px] font-semibold text-fg">
                Expected steps
              </h3>
              <div className="mt-2 flex flex-wrap gap-2">
                {selectedTemplate.expected_activities.map((activity) => (
                  <span
                    key={activity}
                    className="rounded-md bg-tint px-2.5 py-1 text-[12px] font-medium text-fg-secondary"
                  >
                    {activity}
                  </span>
                ))}
              </div>
            </div>

            {/* KPIs */}
            {selectedTemplate.kpis.length > 0 && (
              <div>
                <h3 className="text-[13px] font-semibold text-fg">
                  KPIs
                </h3>
                <div className="mt-2 space-y-2">
                  {selectedTemplate.kpis.map((kpi, index) => (
                    <div
                      key={index}
                      className="flex items-center justify-between rounded-lg border border-line px-3 py-2"
                    >
                      <div className="flex items-center gap-2">
                        <Target size={14} className="text-fg-muted" />
                        <span className="text-[12px] font-medium text-fg-secondary">
                          {kpi.name}
                        </span>
                      </div>
                      <span className="font-mono text-[12px] text-fg-muted">
                        Target {kpi.target} {kpi.unit}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Anti-patterns */}
            {selectedTemplate.anti_patterns.length > 0 && (
              <div>
                <h3 className="text-[13px] font-semibold text-fg">
                  Patterns to avoid
                </h3>
                <div className="mt-2 space-y-2">
                  {selectedTemplate.anti_patterns.map((pattern, index) => (
                    <div
                      key={index}
                      className="rounded-lg border border-warning-line bg-warning-soft p-3"
                    >
                      <div className="flex items-center gap-2">
                        <AlertTriangle
                          size={14}
                          className="text-warning"
                        />
                        <span className="text-[12px] font-medium text-warning-strong">
                          {pattern.name}
                        </span>
                      </div>
                      <p className="mt-1 text-[12px] text-warning-strong">
                        {pattern.description}
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </Modal>

      {/* Create Template Modal */}
      <Modal
        isOpen={showCreateModal}
        onClose={() => {
          setShowCreateModal(false);
          resetCreateForm();
        }}
        title="Create template"
        size="lg"
        footer={
          <div className="flex items-center gap-3">
            <button
              onClick={() => {
                setShowCreateModal(false);
                resetCreateForm();
              }}
              className="btn-secondary"
            >
              Cancel
            </button>
            <button
              onClick={handleCreateTemplate}
              disabled={createSaving || !createName.trim()}
              className="btn-primary"
            >
              {createSaving ? (
                <div className="flex items-center gap-2">
                  <div className="h-4 w-4 animate-spin rounded-full border-2 border-ink-fg/30 border-t-ink-fg" />
                  Creating…
                </div>
              ) : (
                <>
                  <Save size={16} />
                  Create template
                </>
              )}
            </button>
          </div>
        }
      >
        <div className="space-y-5">
          <div>
            <label className="block text-[12px] font-medium text-fg-muted mb-1.5">
              Name
            </label>
            <input
              type="text"
              value={createName}
              onChange={(e) => setCreateName(e.target.value)}
              placeholder="Invoice approval"
              className="input w-full"
            />
          </div>

          <div>
            <label className="block text-[12px] font-medium text-fg-muted mb-1.5">
              Category
            </label>
            <div className="relative">
              <select
                value={createCategory}
                onChange={(e) => setCreateCategory(e.target.value)}
                className="input w-full appearance-none pr-10 cursor-pointer"
              >
                {templateCategories.map((cat) => (
                  <option key={cat} value={cat}>
                    {cat}
                  </option>
                ))}
              </select>
              <ChevronDown
                size={16}
                className="absolute right-3 top-1/2 -translate-y-1/2 text-fg-faint pointer-events-none"
              />
            </div>
          </div>

          <div>
            <label className="block text-[12px] font-medium text-fg-muted mb-1.5">
              Description
            </label>
            <textarea
              value={createDescription}
              onChange={(e) => setCreateDescription(e.target.value)}
              placeholder="What process this template describes"
              rows={3}
              className="input w-full resize-none"
            />
          </div>

          <div>
            <label className="block text-[12px] font-medium text-fg-muted mb-1.5">
              Expected steps
            </label>
            <input
              type="text"
              value={createActivities}
              onChange={(e) => setCreateActivities(e.target.value)}
              placeholder="Submit request, Review, Approve, Complete"
              className="input w-full"
            />
            <p className="mt-1.5 text-[11px] text-fg-faint">
              Step names, separated by commas
            </p>
          </div>
        </div>
      </Modal>
    </Page>
  );
}
