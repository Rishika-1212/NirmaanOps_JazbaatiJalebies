'use client';

import { FileUp } from 'lucide-react';
import { useRef, useState, type DragEvent } from 'react';
import { useAction } from '@/lib/api/hooks';
import type { ImportPreview, ImportSheet } from '@/lib/api/types';
import { useCockpit, useErrorText, useT } from './context';
import { Badge, Button, DataTable, Panel, Warning } from './ui_compat';

const ACCEPTED = ['.xlsx', '.zip', '.csv', '.json'];
const MAX_TOTAL_BYTES = 50 * 1024 * 1024;
const NONE: string[] = [];
const TOPICS = ['users', 'sites', 'units', 'stock', 'workforce', 'procurement', 'overview', 'assumptions', 'cash', 'obligations', 'specs', 'ledger', 'audit'];

/** Read first, write second: nothing changes until the preview is accepted. */
export function ImporterPanel() {
  const { t } = useT();
  const { notify } = useCockpit();
  const errorText = useErrorText();
  const input = useRef<HTMLInputElement>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [over, setOver] = useState(false);
  const read = useAction<ImportPreview>(NONE);
  const commit = useAction(TOPICS);
  const preview = read.data;
  const rejected = preview?.sheets.reduce((sum, sheet) => sum + sheet.rejected.length, 0) ?? 0;
  const writes = preview?.sheets.reduce((sum, sheet) => sum + sheet.to_insert + sheet.to_update, 0) ?? 0;

  const load = (list: FileList | null): void => {
    const files = Array.from(list ?? []);
    if (files.length === 0 || read.isPending) return;
    commit.reset();
    if (files.some((file) => !ACCEPTED.some((extension) => file.name.toLowerCase().endsWith(extension)))) {
      setProblem(t('Only .xlsx, .zip, .csv and .json files can be read.'));
      return;
    }
    if (files.reduce((sum, file) => sum + file.size, 0) > MAX_TOTAL_BYTES) {
      setProblem(t('These files are over 50 MB together.'));
      return;
    }
    setProblem(null);
    const body = new FormData();
    files.forEach((file) => body.append('files', file));
    read.mutate({ path: '/imports', body, timeoutMs: 120_000 });
  };
  const drop = (event: DragEvent): void => {
    event.preventDefault();
    setOver(false);
    load(event.dataTransfer.files);
  };

  return (
    <Panel title={t('Import sheets')} tone="paper" height={620}>
      <div className="space-y-5 text-sm">
        <div onDragOver={(event) => { event.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={drop} className={`grid justify-items-center gap-3 rounded-2xl border-2 border-dashed p-6 text-center ${over ? 'border-(--accent)' : 'border-current/25'}`}>
          <FileUp size={26} />
          <p>{t('Drop workbooks here, or choose them. Every sheet inside is read.')}</p>
          <p className="text-xs opacity-85">{t('Loading the same sheet again updates matching rows instead of adding them twice.')}</p>
          <Button look="dark" pending={read.isPending} onClick={() => input.current?.click()}>{read.isPending ? t('Reading…') : t('Choose files')}</Button>
          <input ref={input} type="file" multiple accept={ACCEPTED.join(',')} aria-label={t('Choose files')} className="sr-only" tabIndex={-1} onChange={(event) => { load(event.target.files); event.target.value = ''; }} />
        </div>
        {(problem || read.error) && <Warning>{problem ?? errorText(read.error)}</Warning>}
        {preview && (
          <>
            <div className="overflow-x-auto">
              <DataTable<ImportSheet> caption={t('Sheets found')} rows={preview.sheets} rowKey={(row) => `${row.file_name}/${row.sheet_name}`} empty={t('No sheets were found.')} columns={[
                { key: 'sheet', header: t('Sheet'), render: (row) => <span className="font-medium">{row.sheet_name}<span className="block text-xs font-normal opacity-85">{row.file_name}</span></span> },
                { key: 'target', header: t('Goes to'), render: (row) => row.target ?? <Badge>{t('Not recognised, skipped')}</Badge> },
                { key: 'new', header: t('New'), numeric: true, render: (row) => <span className="num">{row.to_insert}</span> },
                { key: 'update', header: t('Updated'), numeric: true, render: (row) => <span className="num">{row.to_update}</span> },
                { key: 'same', header: t('Unchanged'), numeric: true, render: (row) => <span className="num">{row.unchanged}</span> },
                { key: 'rejected', header: t('Not accepted'), numeric: true, render: (row) => <span className="num">{row.rejected.length}</span> },
              ]} />
            </div>
            {preview.skill_synonyms.length > 0 && (
              <section><h3 className="mb-2 font-medium">{t('Skill names matched')}</h3>
                <ul className="flex flex-wrap gap-2">{preview.skill_synonyms.map((item) => <li key={`${item.from_text}>${item.to_skill}`}><Badge>{item.from_text} → {item.to_skill}{item.confirmed ? '' : ` · ${t('please check')}`}</Badge></li>)}</ul>
              </section>
            )}
            {rejected > 0 && (
              <details open><summary className="font-medium">{t('{n} rows were not accepted', { n: rejected })}</summary>
                <ul className="mt-2 max-h-44 space-y-1 overflow-auto">{preview.sheets.flatMap((sheet) => sheet.rejected.map((row) => <li key={`${sheet.file_name}/${sheet.sheet_name}/${row.row}`}><span className="num">{sheet.sheet_name}:{row.row}</span> {row.reason}</li>))}</ul>
              </details>
            )}
            {commit.error && <Warning>{errorText(commit.error)}</Warning>}
            <div className="flex flex-wrap justify-end gap-2">
              <Button onClick={() => read.reset()}>{t('Discard')}</Button>
              <Button look="primary" disabled={writes === 0} pending={commit.isPending} onClick={() => commit.mutate({ path: `/imports/${encodeURIComponent(preview.id)}/commit`, body: { expected_version: preview.version }, timeoutMs: 120_000 }, { onSuccess: () => { read.reset(); notify('ok', t('Import finished.')); } })}>{t('Import {n} rows', { n: writes })}</Button>
            </div>
          </>
        )}
      </div>
    </Panel>
  );
}
