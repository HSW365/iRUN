// iRUN one-minute film orchestration helpers. Each clip must respect provider limits.
export const FILM_TARGET_SECONDS = 60;
export const CLIP_SECONDS = 10;
export const FILM_SCENES = 6;
export function buildOneMinuteFilmPlan({prompt, characterBible = '', style = '', scenePrompts = []} = {}) {
  const base = String(prompt || '').trim();
  if (!base) throw new Error('A film premise/prompt is required.');
  const beats = ['Establish the world and protagonist.','Introduce the central conflict.','Escalate with a consequential choice.','Reveal a twist or complication.','Build toward the emotional climax.','Resolve the beat and leave a series hook.'];
  const scenes = Array.from({length: FILM_SCENES}, (_, i) => {
    const beat = String(scenePrompts[i] || '').trim() || beats[i];
    return {scene:i+1,targetDurationSeconds:CLIP_SECONDS,prompt:[base,characterBible && 'CHARACTER CONTINUITY: '+characterBible,style && 'VISUAL STYLE: '+style,'SCENE '+(i+1)+' OF 6: '+beat,'Maintain continuity in appearance, wardrobe, location, lighting, lens, and grade. Cinematic framing, purposeful camera movement, specific action, and clean transitions.'].filter(Boolean).join('\n\n')};
  });
  return {targetDurationSeconds:FILM_TARGET_SECONDS,clipDurationSeconds:CLIP_SECONDS,scenes};
}
export function ltxServerReady(env = process.env) { return Boolean(env.LTX_API_KEY); }
