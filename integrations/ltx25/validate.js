// iRUN LTX-2.5 integration service scaffold (server-side only).
// The official API key must remain in server environment variables.
// Implement provider-specific requests using current LTX API documentation.
export function validateLtxRequest(input = {}) {
  const prompt = String(input.prompt || '').trim();
  if (!prompt) throw new Error('A prompt is required');
  const model = ['ltx-2-5-fast','ltx-2-5-pro'].includes(input.model)
    ? input.model : 'ltx-2-5-fast';
  const resolution = ['1280x720','720x1280','1920x1080','1080x1920',
    '2560x1440','1440x2560','3840x2160','2160x3840',
    '720x720','1080x1080'].includes(input.resolution)
    ? input.resolution : '1280x720';
  const fps = [24,25,48,50].includes(Number(input.fps)) ? Number(input.fps) : 24;
  const duration = input.duration === null ? null : Number(input.duration);
  if (duration !== null && (!Number.isFinite(duration) || duration < 6 || duration > 20))
    throw new Error('Duration must be null (auto) or a supported value from 6–20 seconds');
  return {prompt,model,resolution,fps,duration};
}
export function ltxServerReady(env = process.env) {
  return Boolean(env.LTX_API_KEY);
}
