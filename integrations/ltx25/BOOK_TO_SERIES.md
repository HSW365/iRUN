# HSW365 Cinematic Book-to-Series Studio

Turn HSW365 books into serialized one-minute vertical cinematic episodes. This is a production blueprint and prompt pack for iRUN's LTX integration, not a claim that rendering is live.

## Franchise slate
- **Hoodlum Soldier** — origin / identity / survival; establish protagonist, world, core relationships and central stakes.
- **Soldier 2: Convict** — consequences / confinement / pressure / transformation; preserve continuity from book one and avoid glorifying crime.
- **Ride Out** — choices / redemption / family / aftermath; story continuity and emotional payoff.

Adapt only source text and characters the author has supplied or owns. Keep a source-of-truth book bible; don't invent plot details as canonical without author approval.

## Episode format
- 60-second episode: six 10-second shots, assembled with transitions, sound, music, dialogue and subtitles.
- Hook in first 3 seconds; establish scene; build tension; reveal; end with a memorable cliffhanger.
- Every episode includes a short episode title, logline, scene plan, dialogue, visual prompts, shot continuity, and closing hook.
- Character continuity: age range, face/hair, wardrobe, physical traits, voice, mannerisms, relationships. Use reference images where available and authorized.
- Create draft renders, allow author review, and never auto-publish without the owner's explicit publish setting.

## Film-plan prompt template
**Series:** [title]  
**Episode:** [number/title]  
**Adaptation source:** [chapter/page/scene supplied by author]  
**Canon facts:** [verified facts only]  
**Character bible:** [consistent cast details]  
**Location / time / visual style:** [details]  
**Episode goal:** [dramatic beat]  
**Ending hook:** [question / revelation / emotional beat]

### Six-shot structure
1. Hook / striking image (10s)
2. Context / character intention (10s)
3. Conflict / obstacle (10s)
4. Escalation / complication (10s)
5. Emotional turn / decisive action (10s)
6. Cliffhanger / payoff / series hook (10s)

## Production stages
1. Import book chapters, synopsis or author-selected passages.
2. Extract draft story bible, characters, locations, chronology and chapter summaries.
3. Author approves canon bible and season outline.
4. Generate episode scripts; author approves.
5. Generate six scene clips with LTX provider settings that respect actual API limits.
6. Assemble video/audio/subtitles using server-side tools; save project, exports and metadata.
7. Author reviews and approves; publishing is a separate action.

## Series packaging
Create season/episode numbering, recap, opening title card, closing title card, subtitle file, thumbnail prompt, promotional trailer cut, captions and credits. Keep books' real plot and author voice; do not claim generated scenes are book-canon until reviewed.

## Rights, costs and security
Use author-owned/authorized source material, assets, music and reference imagery. Store provider keys server-side, charge credits transparently, and reserve/release credits on job lifecycle. Generation cost, API access, storage, and assembly are not free and must be confirmed before rollout.
