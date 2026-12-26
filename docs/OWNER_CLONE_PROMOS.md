# Owner clone promo drafts

This draft connects the saved owner photo to iRUN's existing UGC renderer for HSW365 and authorized client campaigns. It requires a configured ElevenLabs visual reference/video route, provider budget preflight and IRUN_MOVIE_ALLOW_PAID=1. This does not create a trained voice clone or implement video-to-video motion transfer. Full-body motion, exact facial identity, product appearance, lip sync, brand claims, and duration require human review. The reference may be processed by the configured provider; source reference and final draft are not published to a public iRUN bucket for this mode. No automatic posting.

## Deployment order
1. Apply the private preview bucket migration and verify anonymous access denied.
2. Deploy the owner-only API and worker together, then the Clone Studio page. Do not enable paid generation until the owner approves the cost and provider access is verified.
3. Owner signs in and confirms their saved clone photograph. Create a 15-second HSW365 test with an original full-body movement brief, no third-party assets or music. Review face/body, clothing, foot contact, camera, disclosure, and quality; reject artifacts and stills.
4. Test a spoken original brand promo separately, checking the line, lip sync, voice and disclosure. Generated dialogue is not a verified clone of the owner's voice.
5. Check signed URLs work in the owner's session, expire, and are never exposed in a public URL. Then test the authorized client-brand workflow. Review before sharing.

## Offline checks performed
Python AST syntax for both edited Python modules and Node syntax for the Clone Studio inline JavaScript. No live provider render, Deno typecheck, DB migration, production deployment, or paid job was executed.
