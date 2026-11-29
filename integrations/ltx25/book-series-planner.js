// Draft book-to-series episode planner. This produces a structured prompt plan, not renders.
export const SERIES_SHOT_SECONDS = 10;
export const SERIES_SHOT_COUNT = 6;
export const SERIES_EPISODE_SECONDS = SERIES_SHOT_SECONDS * SERIES_SHOT_COUNT;

const shotBeats = [
  'Open on a compelling hook and image.',
  'Establish context, character goal and stakes.',
  'Introduce conflict or resistance.',
  'Escalate with a complication or reveal.',
  'Deliver an emotional turn or decisive action.',
  'End on a cliffhanger or resonant payoff.'
];

export function buildBookSeriesEpisodePlan({
  seriesTitle, episodeNumber, episodeTitle, premise, canonFacts = '',
  characterBible = '', visualStyle = '', location = '', sourceExcerpt = '',
  sceneBeats = []
} = {}) {
  if (!String(seriesTitle || '').trim()) throw new Error('Series title is required.');
  if (!String(premise || '').trim()) throw new Error('Episode premise is required.');
  const base = [
    'SERIES: ' + seriesTitle,
    'EPISODE: ' + (episodeNumber ?? 'TBD') + ' — ' + (episodeTitle || 'Untitled'),
    'PREMISE: ' + premise,
    sourceExcerpt && 'AUTHOR-SUPPLIED SOURCE: ' + sourceExcerpt,
    canonFacts && 'CANON — preserve these facts: ' + canonFacts,
    characterBible && 'CHARACTER CONTINUITY: ' + characterBible,
    location && 'SETTING: ' + location,
    visualStyle && 'VISUAL STYLE: ' + visualStyle,
    'Vertical cinematic framing, naturalistic performances, purposeful camera motion, consistent characters and scene continuity. Do not add story facts that contradict the supplied canon.'
  ].filter(Boolean).join('\n\n');
  const scenes = shotBeats.map((beat, i) => ({
    scene: i + 1,
    targetDurationSeconds: SERIES_SHOT_SECONDS,
    beat: String(sceneBeats[i] || '').trim() || beat,
    prompt: [base, 'SHOT ' + (i + 1) + ' OF 6: ' + (String(sceneBeats[i] || '').trim() || beat),
      'This shot should play as a coherent cinematic moment, with dialogue/action that fits approximately 10 seconds. Maintain visual and audio continuity.'].join('\n\n')
  }));
  return { seriesTitle, episodeNumber, episodeTitle, targetDurationSeconds: SERIES_EPISODE_SECONDS, scenes, status: 'draft-plan-only' };
}
