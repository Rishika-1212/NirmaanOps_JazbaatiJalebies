'use client';

import { ChartNoAxesColumn, Table2 } from 'lucide-react';
import { useState, type ReactNode } from 'react';
import { useT } from '../context';
import { AsOf, IconButton, MathButton, Panel, type PanelProps } from '../ui_compat';

export interface ChartPanelProps extends Omit<PanelProps, 'children' | 'height'> {
  height: number;
  asOf: string | null | undefined;
  traceId?: string | null;
  chart: ReactNode;
  table: ReactNode;
}

/** Every chart has the same numbers as a table, one press away. */
export function ChartPanel({ asOf, traceId, chart, table, action, ...panel }: ChartPanelProps) {
  const { t } = useT();
  const [asTable, setAsTable] = useState(false);
  return (
    <Panel {...panel} action={
      <>
        {action}
        <MathButton traceId={traceId} />
        <IconButton label={t(asTable ? 'Show as chart' : 'Show as table')} aria-pressed={asTable} onClick={() => setAsTable((current) => !current)} className="size-7! bg-current/10 hover:bg-current/20">
          {asTable ? <ChartNoAxesColumn size={15} /> : <Table2 size={15} />}
        </IconButton>
      </>
    }>
      <div className="flex h-full flex-col">
        <div className={`min-h-0 flex-1 ${asTable ? 'overflow-auto' : 'overflow-hidden'}`}>{asTable ? table : chart}</div>
        <AsOf at={asOf} className="mt-2 shrink-0" />
      </div>
    </Panel>
  );
}
