'use client';

import { useState } from 'react';
import type { FieldMaterial, Locale } from '@/lib/api/types';
import { fieldNumber, fieldText } from '@/lib/field/strings';
import { BackIcon, BackspaceIcon, CheckIcon, MaterialIcon, VendorIcon } from './icons';

export interface KeypadEntry {
  material: FieldMaterial;
  quantity: number;
  vendor: { id: string; name: string } | null;
}

export interface IconKeypadProps {
  materials: FieldMaterial[];
  vendors: Array<{ id: string; name: string }>;
  locale: Locale;
  busy: boolean;
  onDone: (entry: KeypadEntry) => void;
  onCancel: () => void;
}

const KEYS = ['1', '2', '3', '4', '5', '6', '7', '8', '9', '.', '0', 'back'] as const;
const MAX_LENGTH = 7;

/** Picture, number, vendor: the whole entry without speaking or reading. */
export function IconKeypad({ materials, vendors, locale, busy, onDone, onCancel }: IconKeypadProps) {
  const [material, setMaterial] = useState<FieldMaterial | null>(null);
  const [digits, setDigits] = useState('');
  const [choosingVendor, setChoosingVendor] = useState(false);
  const quantity = Number(digits);
  const valid = digits !== '' && Number.isFinite(quantity) && quantity > 0;

  const press = (key: (typeof KEYS)[number]): void => {
    setDigits((current) => {
      if (key === 'back') return current.slice(0, -1);
      if (current.length >= MAX_LENGTH || (key === '.' && current.includes('.'))) return current;
      if (key === '.') return current === '' ? '0.' : `${current}.`;
      return current === '0' ? key : current + key;
    });
  };
  const finish = (vendor: KeypadEntry['vendor']): void => {
    if (material && valid) onDone({ material, quantity, vendor });
  };
  const goBack = (): void => {
    if (choosingVendor) setChoosingVendor(false);
    else if (material) {
      setMaterial(null);
      setDigits('');
    } else onCancel();
  };
  const heading = !material ? 'whichMaterial' : choosingVendor ? 'whichVendor' : 'howMany';

  return (
    <section className="w-full text-white">
      <div className="mb-4 flex items-center gap-3">
        <button type="button" onClick={goBack} aria-label={fieldText('back', locale)} className="grid size-14 place-items-center rounded-full bg-white/10 text-3xl">
          <BackIcon />
        </button>
        <h2 className="text-2xl font-semibold">{fieldText(heading, locale)}</h2>
      </div>

      {!material && materials.length === 0 && <p className="rounded-3xl bg-obsidian-2 p-5 text-xl">{fieldText('noMaterials', locale)}</p>}
      {!material && (
        <div className="grid grid-cols-2 gap-3">
          {materials.map((item) => (
            <button key={item.id} type="button" onClick={() => setMaterial(item)} className="grid min-h-32 place-items-center gap-1 rounded-3xl border border-white/10 bg-obsidian-2 p-3 text-xl font-medium">
              <MaterialIcon name={item.icon} className="text-6xl" />
              {item.label[locale]}
            </button>
          ))}
        </div>
      )}

      {material && !choosingVendor && (
        <>
          <div className="flex min-h-24 items-center gap-4 rounded-3xl bg-obsidian-2 px-5">
            <MaterialIcon name={material.icon} className="shrink-0 text-5xl" />
            <output className="num flex-1 text-right text-6xl font-semibold">{digits === '' ? '–' : digits.endsWith('.') ? digits : fieldNumber(quantity, locale)}</output>
            <span className="text-xl text-white/85">{material.unit_label[locale]}</span>
          </div>
          <div className="mt-3 grid grid-cols-3 gap-3">
            {KEYS.map((key) => (
              <button key={key} type="button" onClick={() => press(key)} aria-label={key === 'back' ? fieldText('delete', locale) : key} className="num grid h-[68px] place-items-center rounded-2xl bg-white/10 text-3xl font-medium active:bg-white/20">
                {key === 'back' ? <BackspaceIcon className="text-4xl" /> : key}
              </button>
            ))}
          </div>
          <button type="button" disabled={!valid || busy} onClick={() => (vendors.length > 0 ? setChoosingVendor(true) : finish(null))} className="mt-3 flex min-h-20 w-full items-center justify-center gap-3 rounded-3xl bg-emerald text-2xl font-semibold text-obsidian disabled:opacity-30">
            <CheckIcon className="text-4xl" />{fieldText('next', locale)}
          </button>
        </>
      )}

      {choosingVendor && (
        <div className="grid gap-3">
          {vendors.map((vendor) => (
            <button key={vendor.id} type="button" disabled={busy} onClick={() => finish(vendor)} className="flex min-h-18 items-center gap-4 rounded-3xl bg-obsidian-2 px-5 text-left text-xl font-medium">
              <VendorIcon className="shrink-0 text-4xl" />{vendor.name}
            </button>
          ))}
          <button type="button" disabled={busy} onClick={() => finish(null)} className="min-h-18 rounded-3xl border border-white/20 text-xl">{fieldText('skip', locale)}</button>
        </div>
      )}
    </section>
  );
}
