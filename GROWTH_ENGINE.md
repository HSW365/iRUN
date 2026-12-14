# iRUN Global Growth Engine — Phase 1

Goal: build an authentic audience for HSW365 and convert opt-in interest to customers and supporters. One million followers is a target, not a guarantee.

## Campaign
Six starter scripts in content/queue are compatible with the existing engine. They cover founder/build-in-public, contractor education, creators, affiliates, apparel and NIL. Existing queue order and platform connections apply. Start with draft mode; verify scripts, product links and permissions before live use. No new secrets or paid ads are required by this change.

## Content system
Use education, authentic founder stories, interviews with permission, demonstrations, and community invitations. Test hooks, keep one clear CTA, and distinguish editorial content from promotional content. Affiliate posts require a clear disclosure. Do not invent outcomes, testimonials or statistics. Never buy followers, automate follows, or send unsolicited bulk messages. Use approved platform APIs and opt-in comment/DM flows.

## Feedback loop
Export verified post metrics and attributed qualified leads/sales to a CSV (one post per row, same measurement window). Run:
    python engine/growth.py metrics.csv
Required headers: platform,angle,views,shares,saves,follows,qualified_leads,sales.
Missing metrics stay unknown; incomplete rows are excluded. Default minimum is three posts and 1,000 views per platform/angle. Scores are a heuristic, not an attribution model. Compare within a platform; test winning angles while retaining new experiments. Use UTM links and CRM-confirmed conversions. Run tests with python -m unittest discover -s tests -p test_growth.py.

## Status and next phase
Existing engine handles rendering, TikTok/Instagram/YouTube posting and configured Instagram lead routing. This PR adds campaign seeds, audience-first writer guidance and an offline metrics ranker. Automated metrics ingestion, scheduling optimization, Facebook/LinkedIn publishing, web funnel instrumentation and supporter CRM are not implemented by this PR. Do not imply they are live. Validate production credentials and publishing permissions separately.

## TikTok organic growth intelligence
The read-only collector uses TikTok Display API with the existing authorized iRUN account. Request approval for Display API and scopes video.list and user.info.stats; then reauthorize the account with those scopes (retaining posting scopes). No password is requested. Run separately from publishing jobs to avoid refresh-token rotation races:
    python engine/tiktok_growth.py --account hoodstar365 --out /private/path/hoodstar365-tiktok.json
Use a private output directory outside the repository. The collector ranks public videos by shares per 1,000 views and compares follower totals against the previous snapshot. First snapshot has no growth delta. It cannot read demographics or per-post follower conversion. Compare equal-age posts; use creator analytics for demographics. No automatic follow/like/comment activity. Manual execution until secure scheduling is configured.
Test: python -m unittest discover -s tests -p test_tiktok_growth.py
Official references: https://developers.tiktok.com/docs/en/tiktok-api-v2-video-list/ and https://developers.tiktok.com/docs/en/tiktok-api-v2-get-user-info/.
