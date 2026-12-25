'use client';

import { useCanSeeMoney } from '@/lib/api/hooks';
import { isMoneyField } from '@/lib/api/presentable';
import type { FieldChange } from '@/lib/api/types';
import { humanise } from '@/lib/format';
import { useT } from './context';

function show(value: unknown): string {
  if (value === null || value === undefined) return '–';
  return typeof value === 'object' ? JSON.stringify(value, null, 1) : String(value);
}

/** Before and after, field by field. Money fields say they changed, not to what. */
export function AuditDiffView({ changes }: { changes: FieldChange[] }) {
  const { t } = useT();
  const seesMoney = useCanSeeMoney();
  if (changes.length === 0) return <p className="text-sm opacity-85">{t('No field values were changed.')}</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="text-xs opacity-80"><tr><th className="py-1 pr-3 font-medium">{t('Field')}</th><th className="px-2 font-medium">{t('Before')}</th><th className="px-2 font-medium">{t('After')}</th></tr></thead>
        <tbody>
          {changes.map((change) => {
            const hidden = change.redacted === true || (!seesMoney && isMoneyField(change.field));
            return (
              <tr key={change.field} className="border-t border-current/12 align-top">
                <th scope="row" className="py-2 pr-3 font-normal">{humanise(change.field)}</th>
                {hidden ? <td colSpan={2} className="px-2 py-2 opacity-85">{t('changed, hidden for your role')}</td> : (
                  <>
                    <td className="px-2 py-2"><del className="num whitespace-pre-wrap rounded bg-crimson/15 px-1.5 py-0.5">{show(change.before)}</del></td>
                    <td className="px-2 py-2"><ins className="num whitespace-pre-wrap rounded bg-emerald/18 px-1.5 py-0.5 no-underline">{show(change.after)}</ins></td>
                  </>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
