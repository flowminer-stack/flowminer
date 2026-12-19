import { useEffect, useState } from 'react';
import { describeApiError } from '@/utils/apiError';
import { mining as miningApi } from '@/api/client';
import type { OrgRolesResponse } from '@/types';
import { Users } from 'lucide-react';
import { getCached, setCached } from '@/store/analysisCache';
import { useActiveProcessFilter, filterKey } from '@/store/filterStore';
import { EmptyState, Table, num } from '@/components/ui';
import {
  DetailHeader,
  DetailInset,
  RankBar,
  RankedListCard,
  RankedListDetail,
  RowSelectButton,
  SummaryStrip,
  rankedRowClass,
} from '@/components/patterns';
import { RequestError, RequestProgress } from './analysisKit';
import { plural } from '@/utils/format';

interface Props { eventLogId: string; }

export default function OrgRoles({ eventLogId }: Props) {
  const filters = useActiveProcessFilter(eventLogId);
  const fKey = filterKey(filters);
  const cacheKey = fKey ? `org_roles::${fKey}` : 'org_roles';
  const cached = getCached<OrgRolesResponse>(eventLogId, cacheKey);
  const [data, setData] = useState<OrgRolesResponse | null>(cached);
  const [loading, setLoading] = useState(!cached);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState(0);

  useEffect(() => {
    const existing = getCached<OrgRolesResponse>(eventLogId, cacheKey);
    if (existing) {
      setData(existing);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    miningApi.getOrgRoles(eventLogId, filters)
      .then((d) => {
        setCached(eventLogId, cacheKey, d);
        setData(d);
      })
      .catch((e) => {
        const msg = e?.response?.data?.detail;
        if (typeof msg === 'string' && msg.toLowerCase().includes('resource')) {
          setError('resource');
        } else {
          setError(describeApiError(e, 'Failed to load org roles').message);
        }
      })
      .finally(() => setLoading(false));
    // cacheKey stands in for filters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventLogId, cacheKey]);

  if (loading) return <RequestProgress label="Finding the roles people play" elapsedSec={0} />;

  if (error === 'resource') {
    return (
      <EmptyState
        icon={Users}
        title="Needs a resource column"
        description="Role mining groups people by the activities they do, so the log must say who did each step."
      />
    );
  }

  if (error) return <RequestError message={error} />;
  if (!data || data.roles.length === 0) {
    return (
      <EmptyState
        icon={Users}
        title="No roles found"
        description="The people in this log don't split into distinct groups by the activities they do."
      />
    );
  }

  const roles = data.roles
    .map((role, i) => ({ role, n: i + 1 }))
    .sort((a, b) => b.role.resources.length - a.role.resources.length);
  const max = Math.max(1, ...roles.map((r) => r.role.resources.length));
  const sel = roles[Math.min(selected, roles.length - 1)];

  return (
    <RankedListDetail
      summary={
        <SummaryStrip
          ariaLabel="Roles summary"
          emphasis={false}
          value={data.roles.length.toLocaleString()}
          label={data.roles.length === 1 ? 'role found' : 'roles found'}
        >
          Groups of people who do the same set of activities, found from the log. A role here is what people do, not
          their job title.
        </SummaryStrip>
      }
      list={
        <RankedListCard id="roles-h" title="Roles, largest first" subtitle="Select a role to see its activities and people.">
          <Table minWidth={440}>
            <thead>
              <tr>
                <th scope="col" className="w-[30%]">Role</th>
                <th scope="col">People</th>
                <th scope="col" className="!text-right">Activities</th>
              </tr>
            </thead>
            <tbody>
              {roles.map(({ role, n }, i) => {
                const on = sel.n === n;
                return (
                  <tr key={n} className={rankedRowClass(on)}>
                    <td className="!py-1.5">
                      <RowSelectButton selected={on} onSelect={() => setSelected(i)}>Role {n}</RowSelectButton>
                    </td>
                    <td>
                      <div className="flex items-center gap-2.5">
                        <RankBar share={role.resources.length / max} tone="ink" />
                        <span className="min-w-[36px] text-right font-mono text-fg-secondary">{role.resources.length}</span>
                      </div>
                    </td>
                    <td className={num + ' text-fg-secondary'}>{role.activities.length}</td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        </RankedListCard>
      }
      detailLabel="Selected role"
      detail={
        <>
          <DetailHeader eyebrow="Role" title={`Role ${sel.n}`}>
            {sel.role.resources.length} {sel.role.resources.length === 1 ? 'person does' : 'people do'} these{' '}
            {plural(sel.role.activities.length, 'activity', 'activities')}.
          </DetailHeader>
          <DetailInset title="Activities">
            <div className="flex flex-wrap gap-1.5">
              {sel.role.activities.map((a) => (
                <span key={a} className="rounded-md bg-surface-2 px-2 py-0.5 text-[12.5px] text-fg-secondary">{a}</span>
              ))}
            </div>
          </DetailInset>
          {sel.role.resources.length > 0 && (
            <DetailInset title="People">
              <div className="flex max-h-[240px] flex-wrap gap-1.5 overflow-y-auto">
                {sel.role.resources.map((r) => (
                  <span key={r} className="rounded-md bg-tint px-2 py-0.5 text-[12.5px] text-fg-secondary">{r}</span>
                ))}
              </div>
            </DetailInset>
          )}
        </>
      }
    />
  );
}
