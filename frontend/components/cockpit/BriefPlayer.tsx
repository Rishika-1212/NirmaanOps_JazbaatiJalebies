'use client';

import { Pause, Play } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { useApi, usePreferences } from '@/lib/api/hooks';
import type { Brief } from '@/lib/api/types';
import { playReadBack, stopPlayback } from '@/lib/audio/prompts';
import { unlockAudio } from '@/lib/audio/recorder';
import { useT } from './context';
import { AsOf, Button, Loaded, Panel } from './ui_compat';

export const BRIEF_MAX_WORDS = 110;

/**
 * A brief over the limit is a server fault. It is shown whole with a note, not
 * cut, because the lost ending could be the part that mattered.
 */
export function BriefPlayer({ height }: { height: number }) {
  const { t, locale } = useT();
  const { preferences } = usePreferences();
  const [playing, setPlaying] = useState(false);
  const run = useRef(0);
  const query = useApi<Brief>('brief', `/brief/today?locale=${locale}`);
  useEffect(() => () => { run.current += 1; stopPlayback(); }, []);

  const toggle = async (brief: Brief): Promise<void> => {
    const id = ++run.current;
    if (playing) {
      stopPlayback();
      setPlaying(false);
      return;
    }
    unlockAudio();
    setPlaying(true);
    await playReadBack({ text: brief.text, audioUrl: brief.audio_url }, locale, { rate: preferences.voice_speed });
    if (id === run.current) setPlaying(false);
  };

  return (
    <Panel title={t('Daily brief')} height={height}>
      <Loaded query={query}>
        {(brief) => {
          const words = brief.text.trim().split(/\s+/).filter(Boolean).length;
          return (
            <div className="space-y-4 text-sm">
              <div className="flex flex-wrap items-center gap-3">
                <Button look="light" onClick={() => void toggle(brief)}>{playing ? <Pause size={16} /> : <Play size={16} />}{t(playing ? 'Stop' : 'Play brief')}</Button>
                <span className="num text-xs opacity-85">{t('{n} of {max} words', { n: words, max: BRIEF_MAX_WORDS })}</span><AsOf at={brief.as_of} />
              </div>
              <p className="max-w-prose whitespace-pre-line text-base leading-relaxed">{brief.text}</p>
              {words > BRIEF_MAX_WORDS && <p className="text-amber">{t('This brief is longer than it should be.')}</p>}
            </div>
          );
        }}
      </Loaded>
    </Panel>
  );
}
